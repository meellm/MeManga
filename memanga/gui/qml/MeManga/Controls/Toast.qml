pragma ComponentBehavior: Bound
// One toast: a floating panel with an optional warning/error dot, the
// message and an optional action link. Pure presentation; ToastHost binds
// it to the toast queue.
import QtQuick
import MeManga.Theme

Item {
    id: root

    property Scheme pal: Theme.palette
    property string text: ""
    property string kind: "info" // info, success, warning, error
    property string actionLabel: ""
    property real maxWidth: 520

    // Pointer over the panel or keyboard focus on the action.
    readonly property bool holding: hover.hovered || actionLink.activeFocus
    // Everything on a line except the message.
    readonly property real chromeWidth: 2 * 18
                                        + (dot.visible ? dot.width + row.spacing : 0)
                                        + (actionLink.visible ? actionLink.implicitWidth + row.spacing : 0)

    signal actionTriggered()
    signal heldChanged(bool held)

    implicitWidth: Math.min(maxWidth, chromeWidth + message.implicitWidth)
    implicitHeight: row.implicitHeight + 2 * 11
    width: implicitWidth
    height: implicitHeight

    onHoldingChanged: root.heldChanged(root.holding)

    Accessible.role: Accessible.AlertMessage
    Accessible.name: text

    Repeater {
        model: root.pal.shadowLayers("toast")

        Shadow {
            required property var modelData

            width: root.width
            height: root.height
            radius: 14
            blur: modelData.blur
            spread: modelData.spread
            offsetY: modelData.y
            shadowColor: modelData.color
        }
    }

    Rectangle {
        objectName: "toastPanel"
        anchors.fill: parent
        radius: 14
        antialiasing: true
        color: root.pal.surface
        border.color: root.pal.line
        border.width: 1
    }

    Row {
        id: row

        x: 18
        y: 11
        spacing: 10

        StatusDot {
            id: dot

            objectName: "toastDot"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            size: 7
            tone: root.kind === "error" ? "red" : "amber"
            visible: root.kind === "warning" || root.kind === "error"
        }

        Label {
            id: message

            objectName: "toastText"
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(0, root.width - root.chromeWidth)
            pal: root.pal
            text: root.text
            font: Theme.sans(13.5, Font.Medium)
            wrapMode: Text.Wrap // a long word (a path) breaks too
            maximumLineCount: 3
            Accessible.ignored: true // the panel carries the text
        }

        LinkButton {
            id: actionLink

            objectName: "toastAction"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            text: root.actionLabel
            visible: root.actionLabel !== ""
            onClicked: root.actionTriggered()
        }
    }

    HoverHandler {
        id: hover
    }
}
