pragma Singleton
// Gives the keys to a control together with the reason they came by; a
// control's focus ring follows that reason. Forcing focus onto a control
// that already has the keys keeps its old reason, and from Qt 6.9 a
// closing menu hands the keys back by itself, without a ring, before it
// reports closed. So the reason is set as well.
import QtQuick

QtObject {
    // Untyped: only a control has a reason; any other item is just focused.
    function give(item, reason) {
        item.forceActiveFocus(reason)
        if (item.activeFocus && item.focusReason !== undefined)
            item.focusReason = reason
    }
}
