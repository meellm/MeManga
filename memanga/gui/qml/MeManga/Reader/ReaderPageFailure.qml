// Why a page is not shown, over its stand-in: the message (mono 13 px,
// ink3, centred, 8 px margins) and, for a page that may load another time,
// a small Retry pill 8 px above the slot's bottom. Retry is a tab stop in
// page order; reading keys pressed on it go to the page first (Tab, Space
// and Enter stay with it), and Tab scrolls it into view. Before a retry
// hides it, focus goes to the page.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property ReaderViewModel vm
    required property Item keyTarget
    required property int page
    required property string message
    required property bool canRetry
    // Where the page's top is in the content (to scroll Retry into view).
    property real contentY: 0
    property Scheme pal: Theme.palette

    // Focus to the page first: the button is about to hide.
    function retryNow() {
        if (retry.activeFocus)
            root.keyTarget.forceActiveFocus(Qt.OtherFocusReason)
        root.vm.retry(root.page)
    }

    objectName: "pageFailure"

    Label {
        objectName: "pageFailureText"
        x: 8
        y: 8
        width: Math.max(0, root.width - 16)
        height: Math.max(0, (root.canRetry ? retry.y - 8 : root.height - 8) - 8)
        pal: root.pal
        text: root.message
        font: Theme.mono(13)
        tone: "ink3"
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }

    PillButton {
        id: retry

        objectName: "pageRetry"
        x: Math.round((root.width - width) / 2)
        y: root.height - 8 - height
        visible: root.canRetry
        pal: root.pal
        variant: "surface"
        size: "s"
        text: qsTr("Retry")
        focusPolicy: Qt.TabFocus
        Accessible.name: qsTr("Retry page %1").arg(root.page + 1)
        onClicked: root.retryNow()
        onActiveFocusChanged: {
            if (activeFocus && (focusReason === Qt.TabFocusReason
                                || focusReason === Qt.BacktabFocusReason))
                root.vm.reveal(root.contentY + retry.y, retry.height)
        }

        Keys.onPressed: event => {
            switch (event.key) {
            case Qt.Key_Tab:
            case Qt.Key_Backtab:
            case Qt.Key_Space:
                event.accepted = false
                return
            case Qt.Key_Return:
            case Qt.Key_Enter:
                event.accepted = true
                root.retryNow()
                return
            default:
                // R retries this page too: the page takes focus first.
                if (event.key === Qt.Key_R)
                    root.keyTarget.forceActiveFocus(Qt.OtherFocusReason)
                event.accepted = root.vm.key(event.key, event.modifiers, event.isAutoRepeat)
            }
        }
    }
}
