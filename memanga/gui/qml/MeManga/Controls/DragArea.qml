// The empty part of a bar while MeManga draws its own title bar: a press
// and a move of 4 px or more lets the system move the window (asked
// inside the press, once per press); a double click maximises or
// restores. Placed under the bar's controls, which take their own
// presses. Takes nothing with the system frame (native mode), when the
// system moves the window from the bar itself (`chrome.systemCaption`)
// or in fullscreen.
import QtQuick
import MeManga.Backend

MouseArea {
    id: root

    required property WindowChrome chrome
    property point pressedAt: Qt.point(0, 0)
    property bool moving: false

    anchors.fill: parent
    enabled: root.chrome.mode === "custom" && !root.chrome.systemCaption && !root.chrome.fullscreen
    acceptedButtons: Qt.LeftButton

    onPressed: mouse => {
        root.pressedAt = Qt.point(mouse.x, mouse.y)
        root.moving = false
    }
    onPositionChanged: mouse => {
        if (root.moving || !root.pressed)
            return
        if (Math.abs(mouse.x - root.pressedAt.x) >= 4 || Math.abs(mouse.y - root.pressedAt.y) >= 4) {
            root.moving = true
            root.chrome.startMove()
        }
    }
    onReleased: root.moving = false
    onCanceled: root.moving = false
    onDoubleClicked: root.chrome.toggleMaximize()
}
