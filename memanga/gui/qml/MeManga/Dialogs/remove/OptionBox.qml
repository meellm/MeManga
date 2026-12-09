// One choice of "Remove series": a full-width row on sunk with a 16 px box
// (checked: accent with a check) and its label, wrapped. The whole row is
// the target; a click, Space or Enter toggles it. (The shared CheckBox has
// no row fill and a small focus ring, so the row is its own control.)
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

T.CheckBox {
    id: root

    property Scheme pal: Theme.palette

    function userToggle() {
        root.toggle()
        root.toggled()
    }

    spacing: 10
    topPadding: 12
    bottomPadding: 12
    leftPadding: 14
    rightPadding: 14
    tristate: false
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    implicitWidth: 16 + spacing + label.implicitWidth + leftPadding + rightPadding
    implicitHeight: Math.max(label.implicitHeight, 16) + topPadding + bottomPadding

    Accessible.role: Accessible.CheckBox
    Accessible.name: text
    Accessible.checkable: true
    Accessible.checked: checked

    Keys.onReturnPressed: root.userToggle()
    Keys.onEnterPressed: root.userToggle()

    background: Rectangle {
        objectName: "optionFill"
        radius: 14
        color: root.pal.sunk
    }

    indicator: Rectangle {
        objectName: "optionBox"
        x: root.leftPadding
        y: root.topPadding + (root.availableHeight - height) / 2
        width: 16
        height: 16
        radius: 5
        border.width: 1.5
        border.color: root.checked ? root.pal.accent : root.pal.off
        color: root.checked ? root.pal.accent : "transparent"

        Icon {
            objectName: "optionTick"
            anchors.centerIn: parent
            visible: root.checked
            pal: root.pal
            name: "check"
            size: 11
            color: root.pal.accentInk
        }
    }

    contentItem: Label {
        id: label

        objectName: "optionLabel"
        leftPadding: 16 + root.spacing
        pal: root.pal
        font: Theme.sans(13.5)
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        verticalAlignment: Text.AlignVCenter
        text: root.text
        Accessible.ignored: true
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: 14
    }
}
