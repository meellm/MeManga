// A check box with its visible label. No third state.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.CheckBox {
    id: root

    property Scheme pal: Theme.palette

    spacing: 10
    padding: 0
    topPadding: 2
    bottomPadding: 2
    tristate: false
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: Math.max(contentItem.implicitHeight, 16) + topPadding + bottomPadding
    opacity: enabled ? 1 : Theme.disabledOpacity

    Accessible.role: Accessible.CheckBox
    Accessible.name: text

    Keys.onReturnPressed: root.userToggle()
    Keys.onEnterPressed: root.userToggle()

    function userToggle() {
        root.toggle()
        root.toggled()
    }

    indicator: Rectangle {
        objectName: "checkBox"
        x: root.leftPadding
        y: root.topPadding + (root.availableHeight - height) / 2
        width: 16
        height: 16
        radius: 5
        border.width: root.checked ? 0 : 1.5
        border.color: root.pal.off
        color: root.checked ? root.pal.accent : "transparent"

        Icon {
            objectName: "checkTick"
            anchors.centerIn: parent
            name: "check"
            pal: root.pal
            size: 10
            color: root.pal.accentInk
            visible: root.checked
        }
    }

    contentItem: Label {
        objectName: "checkLabel"
        leftPadding: 16 + root.spacing
        pal: root.pal
        text: root.text
        font: Theme.sans(13.5)
        wrapMode: Text.WordWrap
        verticalAlignment: Text.AlignVCenter
        Accessible.ignored: true
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: 6
    }
}
