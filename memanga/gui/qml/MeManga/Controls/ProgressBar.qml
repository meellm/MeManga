// A thin progress bar: `value` filled, an optional lighter `secondValue`
// right after it. Values are fractions, clamped to 0..1. While the value
// is unknown (`indeterminate`) a short segment moves along the track; it
// stays in the middle when motion is off.
import QtQuick
import MeManga.Theme

Item {
    id: root

    property Scheme pal: Theme.palette
    property real value: 0
    property real secondValue: 0
    property real thickness: 5 // 3 on covers, 5 in rows, 8 on the detail page
    property string tone: "accent"
    property string track: "sunk2" // "sunk2" or "line"
    property string label: "" // accessible name; "" = decorative
    // The fill moves to a new value over 500 ms (CSS `width .5s linear`).
    property bool animated: false
    property bool indeterminate: false

    readonly property real shown: Math.max(0, Math.min(1, value))
    readonly property real secondShown: Math.max(0, Math.min(secondValue, 1 - shown))

    implicitWidth: 120
    implicitHeight: thickness
    clip: indeterminate

    Accessible.role: Accessible.ProgressBar
    Accessible.name: label
    Accessible.ignored: label === ""

    Rectangle {
        objectName: "barTrack"
        anchors.fill: parent
        radius: root.thickness / 2
        color: root.track === "line" ? root.pal.line : root.pal.sunk2
    }

    // Starts half a thickness under the fill's rounded end; the fill is
    // drawn on top, so the joint is square.
    Rectangle {
        objectName: "barSecond"
        x: Math.max(0, fill.width - root.thickness / 2)
        width: root.width * root.secondShown + (fill.width - x)
        height: root.thickness
        radius: root.thickness / 2
        color: root.pal.tone(root.tone)
        opacity: 0.38
        visible: root.secondShown > 0
    }

    Rectangle {
        id: fill

        objectName: "barFill"
        visible: !root.indeterminate
        width: root.width * root.shown
        height: root.thickness
        radius: root.thickness / 2
        color: root.pal.tone(root.tone)

        Behavior on width {
            enabled: root.animated

            NumberAnimation {
                duration: 500
                easing.type: Easing.Linear
            }
        }
    }

    Rectangle {
        id: moving

        objectName: "barMoving"
        visible: root.indeterminate
        width: root.width * 0.3
        height: root.thickness
        radius: root.thickness / 2
        x: (root.width - width) / 2
        color: root.pal.tone(root.tone)

        NumberAnimation on x {
            running: root.indeterminate && Theme.motion && root.visible
            from: -moving.width
            to: root.width
            duration: 1400
            loops: Animation.Infinite
        }
    }
}
