// A button of a chapter panel: the accent pill (padding 12/20, 14 px
// DemiBold on the accent) or the ghost one (padding 10/20, 13.5 px Medium
// in ink2, sunk2 when hovered), both fully round. Reached by Tab only;
// the reader's key rule as on the bar (reading keys go to the page first;
// Tab, Space and Enter stay, an auto-repeated Return clicks nothing).
// Says `revealed()` when Tab or Backtab brings focus to it.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

T.AbstractButton {
    id: root

    required property ReaderViewModel vm
    property Scheme pal: Theme.palette
    property bool accent: false

    signal revealed

    hoverEnabled: true
    focusPolicy: Qt.TabFocus
    topPadding: accent ? 12 : 10
    bottomPadding: topPadding
    leftPadding: 20
    rightPadding: 20
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding

    Accessible.role: Accessible.Button
    Accessible.name: text

    onActiveFocusChanged: {
        if (activeFocus && (focusReason === Qt.TabFocusReason
                            || focusReason === Qt.BacktabFocusReason))
            root.revealed()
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
            if (!event.isAutoRepeat)
                root.clicked()
            return
        default:
            event.accepted = root.vm.key(event.key, event.modifiers, event.isAutoRepeat)
        }
    }

    background: Rectangle {
        objectName: "panelButtonFill"
        radius: height / 2
        color: root.accent ? root.pal.accent
             : root.hovered || root.down ? root.pal.sunk2 : "transparent"
    }

    contentItem: Label {
        objectName: "panelButtonText"
        pal: root.pal
        text: root.text
        font: root.accent ? Theme.sans(14, Font.DemiBold) : Theme.sans(13.5, Font.Medium)
        color: root.accent ? root.pal.accentInk : root.pal.ink2
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        Accessible.ignored: true
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: root.height / 2
    }
}
