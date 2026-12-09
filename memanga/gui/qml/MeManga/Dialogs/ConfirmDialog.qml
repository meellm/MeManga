// A yes/no question: a message, Cancel and a confirm button (red when the
// action destroys something). Cancel has the initial focus unless
// confirmIsDefault. With an empty cancelLabel it is a notice: one button,
// focused, and the whole message (the body scrolls when it is long).
import QtQuick
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    property string message: ""
    property string confirmLabel: ""
    property string cancelLabel: qsTr("Cancel")
    property bool danger: false
    property bool confirmIsDefault: false
    readonly property bool notice: cancelLabel === ""

    panelWidth: 520
    closeOnOutside: false
    initialFocusItem: confirmIsDefault || notice ? acceptButton : cancelButton

    Label {
        objectName: "confirmMessage"
        width: parent ? parent.width : 0
        pal: root.pal
        text: root.message
        tone: "ink2"
        wrapMode: Text.WordWrap
        maximumLineCount: root.notice ? 400 : 12
    }

    footer: [
        PillButton {
            id: cancelButton

            objectName: "confirmCancel"
            visible: !root.notice
            pal: root.pal
            variant: "quiet"
            text: root.cancelLabel
            onClicked: root.close()
        },
        PillButton {
            id: acceptButton

            objectName: "confirmAccept"
            pal: root.pal
            variant: root.danger ? "danger" : "primary"
            text: root.confirmLabel
            onClicked: root.accept()
        }
    ]
}
