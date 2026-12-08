// A text-only button in a tone colour ("Check now", "Show all").
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.AbstractButton {
    id: root

    property Scheme pal: Theme.palette
    property string tone: "accent" // accent, ink2, red, amber
    property real px: 13
    property string toolTip: ""

    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    padding: 0
    topPadding: 2
    bottomPadding: 2
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
    opacity: enabled ? 1 : Theme.disabledOpacity

    Accessible.role: Accessible.Button
    Accessible.name: text

    Keys.onReturnPressed: root.clicked()
    Keys.onEnterPressed: root.clicked()

    contentItem: Label {
        objectName: "buttonText"
        text: root.text
        pal: root.pal
        font: Theme.sans(root.px, Font.DemiBold)
        color: root.pal.tone(root.tone)
        opacity: root.down ? Theme.pressedOpacity : root.hovered ? Theme.hoverOpacity : 1
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: 4
    }

    TooltipLoader {
        owner: root
        pal: root.pal
        text: root.toolTip
    }
}
