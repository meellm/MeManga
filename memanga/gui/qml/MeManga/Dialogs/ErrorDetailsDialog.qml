// "Error details" (App.errorDetails): the notice when only part of the
// error was kept, the message, the whole masked error in a selectable
// box (Tab and Shift+Tab leave it), the masking hint, then "Copy details"
// and "Close". Esc and Enter close; Enter in the box with a selection
// does not (Ctrl+C copies the selection there). Error text comes from
// sites and the system: plain text everywhere.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property ErrorDetailsViewModel ed: App.errorDetails

    title: root.ed.title
    panelWidth: 560
    titlePx: 32
    closeOnOutside: true
    initialFocusItem: errorText

    Label {
        objectName: "errorNotice"
        visible: text !== ""
        width: parent ? parent.width : 0
        pal: root.pal
        tone: "amber"
        font: Theme.sans(13)
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        text: root.ed.notice
    }

    Label {
        objectName: "errorSummary"
        visible: text !== ""
        width: parent ? parent.width : 0
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(14)
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        text: root.ed.summary
    }

    Rectangle {
        id: box

        objectName: "errorBox"
        width: parent ? parent.width : 0
        height: Math.max(140, Math.min(errorText.implicitHeight + 24, 320))
        radius: 12
        color: root.pal.sunk

        Flickable {
            id: flick

            // The least scroll that shows the cursor (keys move it).
            function showCursor() {
                const r = errorText.cursorRectangle
                if (r.y < contentY)
                    contentY = Math.max(0, r.y)
                else if (r.y + r.height > contentY + height)
                    contentY = Math.min(contentHeight - height, r.y + r.height - height)
            }

            objectName: "errorFlick"
            anchors.fill: parent
            contentWidth: width
            contentHeight: errorText.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            clip: true

            ScrollBar.vertical: ScrollBar {
                pal: root.pal
            }

            TextEdit {
                id: errorText

                objectName: "errorText"
                width: flick.width
                padding: 12
                text: root.ed.text
                readOnly: true
                selectByMouse: true
                selectByKeyboard: true
                persistentSelection: false
                textFormat: TextEdit.PlainText
                wrapMode: TextEdit.Wrap
                font: Theme.mono(12.5)
                color: root.pal.ink
                selectionColor: root.pal.selection
                selectedTextColor: root.pal.selectionInk
                activeFocusOnTab: true
                Accessible.role: Accessible.EditableText
                Accessible.name: root.ed.textName
                Accessible.description: root.ed.notice
                Accessible.readOnly: true

                onCursorRectangleChanged: if (activeFocus) flick.showCursor()
                // Tab and Shift+Tab leave the box (before the box sees them).
                Keys.onTabPressed: errorText.nextItemInFocusChain(true)
                                            .forceActiveFocus(Qt.TabFocusReason)
                Keys.onBacktabPressed: errorText.nextItemInFocusChain(false)
                                                .forceActiveFocus(Qt.BacktabFocusReason)
                // With a selection Enter stays in the box; otherwise it
                // goes on to the dialog, which closes.
                Keys.onReturnPressed: event => event.accepted = selectedText !== ""
                Keys.onEnterPressed: event => event.accepted = selectedText !== ""
            }
        }

        FocusRing {
            pal: root.pal
            active: errorText.activeFocus
            cornerRadius: box.radius
        }
    }

    Label {
        objectName: "errorMaskHint"
        width: parent ? parent.width : 0
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        text: qsTr("Passwords, tokens, e-mail addresses and your home folder are masked in this text and when copied.")
    }

    footer: [
        PillButton {
            id: copyButton

            objectName: "errorCopy"
            pal: root.pal
            fill: "sunk2"
            px: 14
            weight: Font.Medium
            sidePadding: 20
            vertPadding: 11
            glyph: "copy"
            text: root.ed.copyLabel
            onClicked: root.ed.copy()
        },
        PillButton {
            objectName: "errorClose"
            pal: root.pal
            variant: "primary"
            px: 14
            weight: Font.DemiBold
            sidePadding: 26
            vertPadding: 11
            text: qsTr("Close")
            onClicked: root.close()
        }
    ]
}
