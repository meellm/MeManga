pragma ComponentBehavior: Bound
// Tells the chrome where the shown bar's controls are while the bar is the
// system's caption (`chrome.systemCaption`): the bar's bottom edge, the
// box of each visible control in `items` (a press there is the control's
// own) and the maximise button's box, all in the window's logical pixels
// (`chrome.setBar`). Collected once after any of them moves, resizes,
// shows or hides, after the bar does, and when it becomes the shown bar.
// Draws nothing.
import QtQuick
import MeManga.Backend

Item {
    id: root

    required property WindowChrome chrome
    required property Item bar
    // The bar's controls (a JS array of items).
    property var items: []
    property Item maxButton: null
    readonly property bool active: root.chrome.systemCaption && root.bar.visible

    // [x, y, width, height] of `item` in the window.
    function box(item: Item): var {
        const at = item.mapToItem(null, 0, 0)
        return [at.x, at.y, item.width, item.height]
    }

    function report() {
        if (!root.active)
            return
        const boxes = []
        const items = root.items || []
        for (let i = 0; i < items.length; ++i) {
            const item = items[i]
            if (item && item.visible && item.width > 0 && item.height > 0)
                boxes.push(root.box(item))
        }
        const max = root.maxButton && root.maxButton.visible ? root.box(root.maxButton) : []
        const bottom = root.bar.mapToItem(null, 0, root.bar.height).y
        root.chrome.setBar(bottom, boxes, max)
    }

    function schedule() {
        if (root.active)
            Qt.callLater(root.report)
    }

    objectName: "barRegions"
    width: 0
    height: 0
    visible: false

    Component.onCompleted: root.schedule()
    onActiveChanged: root.schedule()

    Connections {
        target: root.chrome

        function onChanged() {
            root.schedule()
        }
    }

    Connections {
        target: root.bar

        function onWidthChanged() {
            root.schedule()
        }
        function onHeightChanged() {
            root.schedule()
        }
        function onYChanged() {
            root.schedule()
        }
    }

    Instantiator {
        model: (root.items || []).concat(root.maxButton ? [root.maxButton] : [])

        delegate: Connections {
            required property Item modelData

            target: modelData

            function onXChanged() {
                root.schedule()
            }
            function onYChanged() {
                root.schedule()
            }
            function onWidthChanged() {
                root.schedule()
            }
            function onHeightChanged() {
                root.schedule()
            }
            function onVisibleChanged() {
                root.schedule()
            }
        }
    }
}
