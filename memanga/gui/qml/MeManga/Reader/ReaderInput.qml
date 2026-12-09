// The page area's pointer input, under the pages: the wheel, a left drag
// (a pan once 6 px from the press), a pinch, and the cursor. It reports
// plain numbers to the view-model, which decides what moves; the pages'
// own controls (Retry) are above it and keep their presses. Positions
// are in this item's coordinates, which are the view's.
import QtQuick
import MeManga.Backend

Item {
    id: root

    required property ReaderViewModel vm
    // The content is larger than the view on either axis (set by the page).
    property bool overflow: false
    // "closed" while panning, "open" when there is something to pan,
    // else "arrow".
    readonly property string cursorName: drag.active ? "closed" : overflow ? "open" : "arrow"

    objectName: "readerInput"

    WheelHandler {
        target: null
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        onWheel: event => root.vm.wheel(event.angleDelta.x, event.angleDelta.y,
                                        event.pixelDelta.x, event.pixelDelta.y,
                                        event.modifiers, event.x, event.y)
    }

    DragHandler {
        id: drag

        target: null
        acceptedButtons: Qt.LeftButton
        dragThreshold: 6
        cursorShape: Qt.ClosedHandCursor
        onActiveChanged: {
            if (active)
                root.vm.panStarted()
            else
                root.vm.panEnded()
        }
        onCentroidChanged: {
            if (active)
                root.vm.panned(centroid.scenePosition.x - centroid.scenePressPosition.x,
                               centroid.scenePosition.y - centroid.scenePressPosition.y)
        }
    }

    PinchHandler {
        id: pinch

        target: null
        onActiveChanged: {
            if (active)
                root.vm.pinchStarted()
            else
                root.vm.pinchEnded()
        }
        onActiveScaleChanged: root.vm.pinch(activeScale, centroid.position.x, centroid.position.y)
    }

    HoverHandler {
        cursorShape: root.cursorName === "closed" ? Qt.ClosedHandCursor
                     : root.cursorName === "open" ? Qt.OpenHandCursor : Qt.ArrowCursor
    }
}
