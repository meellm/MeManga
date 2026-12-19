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

    // Pointer over the shown panel, or keyboard focus on its shown action.
    // Qt leaves the focus on an item that is hidden, so a toast that left
    // must not hold the next one.
    readonly property bool holding: root.visible
                                    && (hover.hovered
                                        || (actionLink.visible && actionLink.activeFocus))
    // The control that had the keys before the action took them.
    property Item focusBefore: null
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

    // The action left the screen with the keys: they go back to the control
    // that had them, or the action just lets go.
    function giveFocusBack() {
        const target = root.focusBefore
        if (target && target.visible && target.enabled)
            target.forceActiveFocus(Qt.OtherFocusReason)
        else
            actionLink.focus = false
    }

    Connections {
        target: root.Window.window

        function onActiveFocusItemChanged() {
            const item = root.Window.window.activeFocusItem
            if (item && item !== actionLink)
                root.focusBefore = item
        }
    }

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
            // A click runs the action and leaves the keys where they were.
            focusPolicy: Qt.TabFocus
            // Used: the keys go back first, so the next toast's action is
            // not focused, and the toast not held, unasked.
            onClicked: {
                if (actionLink.activeFocus)
                    root.giveFocusBack()
                root.actionTriggered()
            }
            // Also when the whole toast hides: visible is the effective one.
            onVisibleChanged: if (!actionLink.visible && actionLink.activeFocus) root.giveFocusBack()
        }
    }

    HoverHandler {
        id: hover
    }
}
