// A control of the reader's top bar: padding 6/12, radius 8, a 12 px
// glyph and a 13 px Medium label in ink2; hovered, a sunk2 fill and ink.
// Reached by Tab only (as the widget reader's bar). Reading keys pressed
// while it has focus go to the page first (`vm.key`); Tab, Space and
// Enter stay with the button (an auto-repeated Return clicks nothing).
// Other bar controls replace the background and content and keep this
// key rule.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

T.AbstractButton {
    id: root

    required property ReaderViewModel vm
    property Scheme pal: Theme.palette
    property string glyph: ""
    property string toolTip: ""
    property real cornerRadius: 8

    hoverEnabled: true
    focusPolicy: Qt.TabFocus
    topPadding: 6
    bottomPadding: 6
    leftPadding: 12
    rightPadding: 12
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
    opacity: enabled ? 1 : Theme.disabledOpacity

    Accessible.role: Accessible.Button
    Accessible.name: text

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
            if (!event.isAutoRepeat)
                root.clicked()
            return
        default:
            event.accepted = root.vm.key(event.key, event.modifiers, event.isAutoRepeat)
        }
    }

    background: Rectangle {
        objectName: "barButtonFill"
        radius: root.cornerRadius
        color: root.hovered || root.down ? root.pal.sunk2 : "transparent"
    }

    contentItem: Row {
        spacing: 6

        Icon {
            objectName: "barButtonGlyph"
            anchors.verticalCenter: parent.verticalCenter
            visible: root.glyph !== ""
            pal: root.pal
            name: root.glyph
            size: 12
            color: label.color
        }
        Label {
            id: label

            objectName: "barButtonText"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            text: root.text
            font: Theme.sans(13, Font.Medium)
            tone: root.hovered ? "ink" : "ink2"
            Accessible.ignored: true
        }
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: root.cornerRadius
    }

    TooltipLoader {
        owner: root
        pal: root.pal
        text: root.toolTip
    }
}
