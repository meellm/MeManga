// The scrolling area of a page: content centred and capped at `maxWidth`,
// scrolled by the wheel or touchpad, PageUp / PageDown / Home / End and the
// scroll bar. Never by dragging (text selection and buttons would fight
// it). A control reached with Tab is scrolled into view.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

Flickable {
    id: root

    property Scheme pal: Theme.palette
    property real maxWidth: Metrics.pageMaxWidth
    property real topPad: Metrics.pagePadTop
    property real bottomPad: Metrics.pagePadBottom
    // The height of a bar laid over the viewport's bottom; a control
    // scrolled into view is never left behind it.
    property real bottomInset: 0
    property alias spacing: column.spacing
    default property alias content: column.data

    readonly property real maxContentY: Math.max(0, contentHeight - height)

    // Moves by dy within the content; returns whether the position changed.
    function scrollBy(dy) {
        const target = Math.max(0, Math.min(maxContentY, contentY + dy))
        if (target === contentY)
            return false
        contentY = target
        return true
    }
    function scrollToTop() {
        contentY = 0
    }
    // Scrolls the least distance that shows `item` with a 12 px margin.
    function ensureVisible(item) {
        if (!item)
            return
        const top = item.mapToItem(root.contentItem, 0, 0).y
        ensureSpan(top, top + item.height)
    }
    // The same for the content span from `top` to `bottom` (content
    // coordinates), for rows that are not items yet.
    function ensureSpan(top, bottom) {
        const margin = 12
        if (top - margin < contentY)
            contentY = Math.max(0, top - margin)
        else if (bottom + margin > contentY + height - bottomInset)
            contentY = Math.min(maxContentY, bottom + margin - height + bottomInset)
    }
    // The reason a control or a text field took the focus; other items
    // have none (undefined). Untyped: the focus item may be any of them.
    function focusReasonOf(item) {
        return item.focusReason
    }

    function isInside(item) {
        for (let p = item; p; p = p.parent) {
            if (p === column)
                return true
        }
        return false
    }

    interactive: false
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    activeFocusOnTab: false
    contentWidth: width
    contentHeight: column.height + topPad + bottomPad

    Accessible.role: Accessible.Pane

    T.ScrollBar.vertical: ScrollBar {
        pal: root.pal
    }

    Keys.onPressed: event => {
        switch (event.key) {
        case Qt.Key_PageDown:
            root.scrollBy(root.height * Metrics.pageStepFactor)
            break
        case Qt.Key_PageUp:
            root.scrollBy(-root.height * Metrics.pageStepFactor)
            break
        case Qt.Key_Home:
            root.scrollToTop()
            break
        case Qt.Key_End:
            root.contentY = root.maxContentY
            break
        default:
            return
        }
        event.accepted = true
    }

    // Blocks the wheel from outer scrollers only while there is something
    // to scroll here.
    WheelHandler {
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        blocking: root.maxContentY > 0
        onWheel: event => root.scrollBy(event.pixelDelta.y !== 0
                                        ? -event.pixelDelta.y
                                        : -event.angleDelta.y / 120 * Metrics.wheelStep)
    }

    // Keyboard users never lose the focused control off screen. Only
    // controls report a focus reason in Qt 6.8 (Item gains it later).
    Connections {
        target: root.Window.window

        function onActiveFocusItemChanged() {
            const item = root.Window.window ? root.Window.window.activeFocusItem : null
            if (!item || !root.isInside(item))
                return
            const reason = root.focusReasonOf(item)
            if (reason === Qt.TabFocusReason || reason === Qt.BacktabFocusReason)
                root.ensureVisible(item)
        }
    }

    Column {
        id: column

        objectName: "pageColumn"
        x: (root.width - width) / 2
        y: root.topPad
        width: Math.min(root.maxWidth, root.width - 2 * Metrics.pagePadX(root.width))
    }
}
