// The Notifications header, as the Downloads one: the heading with the
// status line 8 px under it at the left; "Mark all read" (while a row is
// tinted) and "Clear all" (while there is a notification) at the right,
// bottom-aligned, 10 px apart. Too narrow for one line: the buttons go
// to a second line 10 px below, left-aligned. A focused button that goes
// hands the focus to the other one, else to `fallbackFocus`.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property NotificationsViewModel vm
    property Item fallbackFocus: null
    // The button that has the focus, kept while it is hidden.
    property Item focusedButton: null
    // What the buttons show from. The row's own visibility follows these,
    // never its buttons' `visible`: a child of a hidden row reads false,
    // so the row could never show again.
    readonly property bool canMarkRead: root.vm !== null && root.vm.canMarkRead
    readonly property bool canClear: root.vm !== null && root.vm.canClear
    // CSS clamp(40px, 5.6vw, 60px) and line-height 1.
    readonly property real headingPx: Math.max(40, Math.min(60, 0.056 * Window.width))
    readonly property real actionsWidth: actions.visible ? actions.implicitWidth : 0
    readonly property real actionsHeight: actions.visible ? actions.implicitHeight : 0
    readonly property bool wraps: actions.visible
                                  && Math.max(heading.implicitWidth, status.implicitWidth)
                                     + 10 + actionsWidth > width

    // A focused button that was hidden (Qt may keep the focus on it or
    // drop it): move the focus to what is still shown.
    function handOff() {
        const gone = root.focusedButton
        if (!gone || gone.visible)
            return
        root.focusedButton = null
        const next = root.canMarkRead ? markRead : root.canClear ? clear : root.fallbackFocus
        if (next)
            next.forceActiveFocus(Qt.TabFocusReason)
    }
    // After a button lost the focus while shown, the focus went elsewhere
    // on purpose.
    function focusLeft(button) {
        if (root.focusedButton === button && button.visible && !button.activeFocus)
            root.focusedButton = null
    }

    height: wraps ? titleColumn.height + 10 + actionsHeight
                  : Math.max(titleColumn.height, actionsHeight)

    Column {
        id: titleColumn

        width: root.wraps || !actions.visible
               ? root.width : Math.max(0, root.width - root.actionsWidth - 10)
        y: root.wraps ? 0 : root.height - height
        spacing: 8

        // One line as high as the font size; the glyphs may reach outside.
        Item {
            width: parent.width
            height: Math.round(root.headingPx)

            Heading {
                id: heading

                objectName: "notificationsHeading"
                y: (parent.height - height) / 2
                width: parent.width
                pal: root.pal
                px: root.headingPx
                spacing: -1
                text: qsTr("Notifications")
            }
        }

        Label {
            id: status

            objectName: "notificationsStatus"
            width: parent.width
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(14)
            text: root.vm ? root.vm.statusText : ""
        }
    }

    Row {
        id: actions

        objectName: "notificationsActions"
        x: root.wraps ? 0 : root.width - width
        y: root.height - height
        spacing: 10
        visible: root.canMarkRead || root.canClear

        PillButton {
            id: markRead

            objectName: "notificationsMarkRead"
            visible: root.canMarkRead
            pal: root.pal
            fill: "sunk2"
            px: 13
            weight: Font.Medium
            sidePadding: 14
            vertPadding: 7
            glyph: "check"
            text: qsTr("Mark all read")
            onClicked: root.vm.markAllRead()
            onActiveFocusChanged: {
                if (activeFocus)
                    root.focusedButton = this
                else
                    Qt.callLater(root.focusLeft, this)
            }
            onVisibleChanged: Qt.callLater(root.handOff)
        }

        PillButton {
            id: clear

            objectName: "notificationsClear"
            visible: root.canClear
            pal: root.pal
            fill: "sunk2"
            px: 13
            weight: Font.Medium
            sidePadding: 14
            vertPadding: 7
            text: qsTr("Clear all")
            onClicked: root.vm.clearAll()
            onActiveFocusChanged: {
                if (activeFocus)
                    root.focusedButton = this
                else
                    Qt.callLater(root.focusLeft, this)
            }
            onVisibleChanged: Qt.callLater(root.handOff)
        }
    }
}
