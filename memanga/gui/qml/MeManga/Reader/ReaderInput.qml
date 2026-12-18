pragma ComponentBehavior: Bound
// The page area's pointer input, under the pages: the wheel, a left drag
// (a pan once 6 px from the press), a left click (a click zone), the
// mouse's Back and Forward buttons, a pinch, and the cursor (blank while
// the view-model hides it in fullscreen and the window is active; the
// pointing hand only over the side thirds that turn). It
// reports plain numbers to the view-model, which decides what moves; the
// pages' own controls (Retry, the chapter panels) are above it and keep
// their presses. Positions are in this item's coordinates, which are the
// view's.
import QtQuick
import MeManga.Backend
import MeManga.Theme

Item {
    id: root

    required property ReaderViewModel vm
    // The content is larger than the view on either axis (set by the page).
    property bool overflow: false
    // A click on a side third turns (set by the page).
    property bool zones: false
    // The press became a drag: its release is no click.
    property bool dragged: false
    // The modifiers held at the press, for its click.
    property int pressModifiers: 0
    // "closed" while panning, "hidden" while the view-model hides it,
    // "open" when there is something to pan, "pointer" when a click on a
    // side third turns (the centre third keeps the arrow), else "arrow".
    readonly property string cursorName: drag.active ? "closed"
                                         : root.vm.cursorHidden && Window.window !== null
                                           && Window.window.active ? "hidden"
                                         : overflow ? "open" : zones ? "pointer" : "arrow"

    function shapeOf(name: string): int {
        return name === "hidden" ? Qt.BlankCursor
             : name === "closed" ? Qt.ClosedHandCursor
             : name === "open" ? Qt.OpenHandCursor
             : name === "pointer" ? Qt.PointingHandCursor : Qt.ArrowCursor
    }

    objectName: "readerInput"

    WheelHandler {
        target: null
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        // Pixels only for a touchpad gesture (Metrics.wheelPixels).
        onWheel: event => {
            const pixels = Metrics.wheelPixels(event)
            root.vm.wheel(event.angleDelta.x, event.angleDelta.y, pixels.x, pixels.y,
                          event.modifiers, event.x, event.y)
        }
    }

    DragHandler {
        id: drag

        target: null
        acceptedButtons: Qt.LeftButton
        dragThreshold: 6
        cursorShape: Qt.ClosedHandCursor
        onActiveChanged: {
            if (active) {
                root.dragged = true
                root.vm.panStarted()
                // The move that crossed the threshold came before the
                // handler was active: follow it now, not at the next move.
                root.vm.panned(centroid.scenePosition.x - centroid.scenePressPosition.x,
                               centroid.scenePosition.y - centroid.scenePressPosition.y)
            } else {
                root.vm.panEnded()
            }
        }
        onCentroidChanged: {
            if (active)
                root.vm.panned(centroid.scenePosition.x - centroid.scenePressPosition.x,
                               centroid.scenePosition.y - centroid.scenePressPosition.y)
        }
    }

    TapHandler {
        id: tap

        acceptedButtons: Qt.LeftButton
        dragThreshold: 6
        onPressedChanged: {
            if (pressed) {
                root.dragged = false
                root.pressModifiers = point.modifiers
                // A press drops the strip's "press again" arming.
                root.vm.pointerPressed()
            }
        }
        onTapped: (eventPoint, button) => {
            if (!root.dragged)
                root.vm.clicked(eventPoint.position.x, root.width, root.pressModifiers)
        }
    }

    TapHandler {
        acceptedButtons: Qt.BackButton | Qt.ForwardButton
        onTapped: (eventPoint, button) => root.vm.mouseTurn(button === Qt.BackButton ? -1 : 1)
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

    // The cursor. A MouseArea's cursor reaches the window as soon as it
    // changes; a pointer handler's waits for the next pointer event, so a
    // pointer at rest would stay shown. They take no button and leave the
    // wheel and hover to the handlers.
    MouseArea {
        objectName: "readerCursor"
        anchors.fill: parent
        acceptedButtons: Qt.NoButton
        cursorShape: root.shapeOf(root.cursorName === "pointer" ? "arrow" : root.cursorName)
    }

    Repeater {
        model: 2

        MouseArea {
            required property int index

            objectName: "readerZoneCursor"
            x: index === 0 ? 0 : root.width * 2 / 3
            width: index === 0 ? root.width / 3 : root.width - x
            height: root.height
            acceptedButtons: Qt.NoButton
            cursorShape: root.shapeOf(root.cursorName)
        }
    }
}
