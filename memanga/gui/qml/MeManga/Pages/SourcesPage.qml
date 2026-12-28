pragma ComponentBehavior: Bound
// The Sources page (App.sources), 1040 px wide at most: one grid of every
// supported source whose header is the top of the page (SourcesTop) and
// whose footer is the line under the grid. Only the tiles in view are
// built, and the page scrolls as one, as the other pages do: by the wheel,
// PageUp / PageDown / Home / End and the scroll bar at the page's edge.
// The grid is one tab stop, after the language pill (SourcesTop.gridStop):
// arrows move between tiles, Space and Enter flip the current tile's
// switch. Ctrl+F focuses the filter.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property alias scroller: scroller
    readonly property Item initialFocusItem: null
    readonly property SourcesViewModel vm: App.sources

    // The grid's header: the page's top padding and SourcesTop.
    component PageTop: Column {
        id: pageTop

        required property Scheme pal
        required property SourcesViewModel vm
        readonly property TextField filterField: top.filterField
        readonly property SourcesTop sourcesTop: top

        signal gridEntered()

        objectName: "pageColumn"

        Item {
            width: 1
            height: Metrics.pagePadTop
        }

        Item {
            width: 1
            height: 22
        }

        SourcesTop {
            id: top

            objectName: "sourcesTop"
            width: pageTop.width
            pal: pageTop.pal
            vm: pageTop.vm
            onGridEntered: pageTop.gridEntered()
        }
    }

    // The reason a control or a text field took the focus; other items
    // have none (undefined). Untyped: the focus item may be any of them.
    function focusReasonOf(item) {
        return item.focusReason
    }

    function focusFilter() {
        const top = grid.pageTop
        const field = top ? top.filterField : null
        if (!field)
            return
        field.forceActiveFocus(Qt.ShortcutFocusReason)
        field.selectAll()
        scroller.ensureVisible(field)
    }

    // Tab and Backtab with the grid itself focused go on from its stop.
    function leaveGrid(event, forward) {
        const top = grid.pageTop
        event.accepted = top !== null && root.Window.activeFocusItem === grid
                && !(event.modifiers & (Qt.ControlModifier | Qt.AltModifier))
                && top.sourcesTop.leaveGrid(forward)
    }

    // Flips the current tile's switch (Space and Enter in the grid).
    function flipCurrent() {
        const tile = grid.currentTile
        grid.showCurrent()
        if (tile && tile.canToggle)
            root.vm.setOn(tile.domain, !tile.on)
    }

    objectName: "page_sources"

    Shortcut {
        sequences: ["Ctrl+F"]
        enabled: root.visible && App.dialogs.depth === 0
        onActivated: root.focusFilter()
    }

    Item {
        id: scroller

        // The page's scrolling, measured from the top of the header.
        readonly property real contentY: grid.contentY - grid.originY
        readonly property real contentHeight: grid.contentHeight
        readonly property real maxContentY: Math.max(0, grid.contentHeight - grid.height)

        // Moves by dy within the content; returns whether the position changed.
        function scrollBy(dy) {
            const target = Math.max(0, Math.min(maxContentY, contentY + dy))
            if (target === contentY)
                return false
            grid.contentY = grid.originY + target
            return true
        }
        function scrollToTop() {
            grid.contentY = grid.originY
        }
        // Scrolls the least distance that shows `item` with a 12 px margin.
        function ensureVisible(item) {
            if (!item)
                return
            const top = item.mapToItem(grid.contentItem, 0, 0).y
            ensureSpan(top, top + item.height)
        }
        // The same for a span in the grid's content coordinates.
        function ensureSpan(top, bottom) {
            const margin = 12
            if (top - margin < grid.contentY)
                grid.contentY = Math.max(grid.originY, top - margin)
            else if (bottom + margin > grid.contentY + grid.height)
                grid.contentY = Math.min(grid.originY + maxContentY, bottom + margin - grid.height)
        }
        function isInside(item) {
            for (let p = item; p; p = p.parent) {
                if (p === grid)
                    return true
            }
            return false
        }

        objectName: "pageScroller"
        anchors.fill: parent
        clip: true
        activeFocusOnTab: false

        Accessible.role: Accessible.Pane

        Keys.onPressed: event => {
            switch (event.key) {
            case Qt.Key_PageDown:
                scroller.scrollBy(scroller.height * Metrics.pageStepFactor)
                break
            case Qt.Key_PageUp:
                scroller.scrollBy(-scroller.height * Metrics.pageStepFactor)
                break
            case Qt.Key_Home:
                scroller.scrollToTop()
                break
            case Qt.Key_End:
                scroller.scrollBy(scroller.maxContentY - scroller.contentY)
                break
            default:
                return
            }
            event.accepted = true
        }

        WheelHandler {
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            blocking: scroller.maxContentY > 0
            onWheel: event => scroller.scrollBy(Metrics.wheelDistance(event))
        }

        // Keyboard users never lose the focused control off screen (the
        // grid keeps its current tile in view itself). A tile never keeps
        // the keys: the view gives its new current tile the focus of its
        // scope (a filter that changes the tiles makes one), which would
        // take them from the filter field being typed in. They go back
        // where they were, with the reason they came there for (by then
        // the control's own reason is the one it lost them for), so a
        // focus ring stays. The grid is one tab stop.
        Connections {
            id: keys

            property Item was: null
            property int wasReason: Qt.OtherFocusReason

            target: root.Window.window

            function onActiveFocusItemChanged() {
                const item = root.Window.window ? root.Window.window.activeFocusItem : null
                const before = keys.was
                const beforeReason = keys.wasReason
                keys.was = item
                const reason = item ? root.focusReasonOf(item) : undefined
                keys.wasReason = reason !== undefined ? reason : Qt.OtherFocusReason
                if (item && item.parent === grid.contentItem && item !== grid.headerItem
                        && item !== grid.footerItem) {
                    const back = before && before !== item && scroller.isInside(before)
                               ? before : grid
                    item.focus = false
                    back.forceActiveFocus(back === before ? beforeReason : Qt.OtherFocusReason)
                    return
                }
                if (!item || item === grid || !scroller.isInside(item))
                    return
                if (reason === Qt.TabFocusReason || reason === Qt.BacktabFocusReason)
                    scroller.ensureVisible(item)
            }
        }

        // A control focused again while it has the keys (a menu closing)
        // changes only its reason.
        Connections {
            target: keys.was
            ignoreUnknownSignals: true

            function onFocusReasonChanged() {
                if (keys.was && keys.was.activeFocus)
                    keys.wasReason = root.focusReasonOf(keys.was)
            }
        }

        GridView {
            id: grid

            readonly property real pageWidth: Math.min(1040, scroller.width - 2 * Metrics.pagePadX(scroller.width))
            readonly property int columns: Math.max(1, Math.floor((pageWidth + 10) / 260))
            // The grid itself has the keys, not a control above it that it holds.
            readonly property bool ownsKeys: activeFocus && Window.activeFocusItem === grid
            readonly property var currentTile: currentItem
            readonly property var pageTop: headerItem
            readonly property HeaderAnchor keepsHeaderStill: HeaderAnchor { view: grid }

            function showCurrent() {
                if (count > 0)
                    positionViewAtIndex(Math.max(0, currentIndex), GridView.Contain)
            }
            function moveTo(index) {
                const target = Math.max(0, Math.min(count - 1, index))
                currentIndex = target
                if (target === 0)
                    scroller.scrollToTop()
                else if (target === count - 1)
                    scroller.scrollBy(scroller.maxContentY)
                showCurrent()
            }

            objectName: "sourcesGrid"
            // One cell gap wider than the page: the last column's gap falls
            // outside it.
            x: (scroller.width - pageWidth) / 2
            width: pageWidth + 10
            height: scroller.height
            cellWidth: (pageWidth + 10) / columns
            cellHeight: 70
            interactive: false
            boundsBehavior: Flickable.StopAtBounds
            reuseItems: true
            keyNavigationEnabled: true
            // Its stop is SourcesTop.gridStop.
            activeFocusOnTab: false
            model: root.vm ? root.vm.supported : null

            Accessible.role: Accessible.List
            Accessible.name: qsTr("All supported sources")

            Keys.onTabPressed: event => root.leaveGrid(event, !(event.modifiers & Qt.ShiftModifier))
            Keys.onBacktabPressed: event => root.leaveGrid(event, false)
            Keys.onSpacePressed: root.flipCurrent()
            Keys.onReturnPressed: root.flipCurrent()
            Keys.onEnterPressed: root.flipCurrent()
            Keys.onPressed: event => {
                if (!ownsKeys || count === 0)
                    return
                const page = columns * Math.max(1, Math.floor(height * Metrics.pageStepFactor / cellHeight))
                switch (event.key) {
                case Qt.Key_PageDown:
                    moveTo(currentIndex + page)
                    break
                case Qt.Key_PageUp:
                    moveTo(currentIndex - page)
                    break
                case Qt.Key_Home:
                    moveTo(0)
                    break
                case Qt.Key_End:
                    moveTo(count - 1)
                    break
                default:
                    return
                }
                event.accepted = true
            }
            // The current tile stays in view while the grid has the keys.
            onCurrentIndexChanged: {
                if (ownsKeys)
                    showCurrent()
            }
            onOwnsKeysChanged: {
                if (ownsKeys)
                    showCurrent()
            }

            // At the page's edge, not the centred grid's. The anchors
            // follow `parent`: it is set after them while the bar is made.
            T.ScrollBar.vertical: ScrollBar {
                parent: scroller
                anchors.top: parent ? parent.top : undefined
                anchors.right: parent ? parent.right : undefined
                anchors.bottom: parent ? parent.bottom : undefined
                pal: root.pal
            }

            header: PageTop {
                width: grid.pageWidth
                pal: root.pal
                vm: root.vm
                onGridEntered: grid.forceActiveFocus(Qt.TabFocusReason)
            }

            delegate: SourceTile {
                width: grid.cellWidth - 10
                height: 60
                pal: root.pal
                vm: root.vm
                current: GridView.isCurrentItem && grid.ownsKeys
            }

            footer: SupportedFooter {
                objectName: "supportedFooter"
                width: grid.pageWidth
                pal: root.pal
                vm: root.vm
            }
        }
    }
}
