// Gives the keys back to the control that had them when the first dialog
// opened, once the last dialog has closed. A closed dialog is destroyed
// with the keys, and Qt hands them to the window (or a control of the
// title bar), not always to its opener. The keys come back with the ring
// they had: a control reached by Tab shows it again. A control that is
// gone, hidden or turned off by then is left alone; a dialog that opened
// a page has hidden its opener with the page it left.
import QtQuick
import MeManga.Backend

Item {
    id: root

    required property Dialogs dialogs
    // The control and its focus reason when the first dialog opened.
    property Item opener: null
    property int reason: Qt.OtherFocusReason
    property bool shown: false

    // A control's reason; other items have none (undefined). Untyped: the
    // focus item may be any item.
    function reasonOf(item) {
        return item.focusReason
    }

    // Sets a control's reason; the ring follows it.
    function setReason(item, reason) {
        item.focusReason = reason
    }

    function giveBack() {
        const item = root.opener
        root.opener = null
        if (!item || root.dialogs.depth > 0 || !item.visible || !item.enabled)
            return
        const keyboard = root.reason === Qt.TabFocusReason
                       || root.reason === Qt.BacktabFocusReason
                       || root.reason === Qt.ShortcutFocusReason
        const reason = keyboard ? Qt.TabFocusReason : Qt.PopupFocusReason
        item.forceActiveFocus(reason)
        // A dialog that closes at once (no fade, or closed before it
        // answered) has already had Qt give the keys back, without a ring,
        // and forcing them onto a control that has them keeps that reason.
        // The ring follows the reason, so it is set as well.
        if (item.activeFocus && root.reasonOf(item) !== undefined)
            root.setReason(item, reason)
    }

    Connections {
        target: root.dialogs

        function onChanged() {
            const shown = root.dialogs.depth > 0
            if (shown === root.shown)
                return
            root.shown = shown
            if (shown) {
                const item = root.Window.activeFocusItem
                root.opener = item
                const reason = item ? root.reasonOf(item) : undefined
                root.reason = reason !== undefined ? reason : Qt.OtherFocusReason
            } else {
                // After the dialog is gone and Qt has placed the keys.
                Qt.callLater(root.giveBack)
            }
        }
    }
}
