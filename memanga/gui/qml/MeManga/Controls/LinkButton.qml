// A text-only button in a tone colour ("Check now", "Show all"), with an
// optional 12 px icon before the text. With `hoverTone` the text takes that
// tone while hovered instead of fading.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.AbstractButton {
    id: root

    property Scheme pal: Theme.palette
    property string tone: "accent" // accent, ink2, red, amber
    property real px: 13
    property int weight: Font.DemiBold
    property string glyph: ""
    property string hoverTone: ""
    property string toolTip: ""
    property bool underline: false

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
        leftPadding: root.glyph !== "" ? 12 + 6 : 0
        font: {
            const f = Theme.sans(root.px, root.weight)
            f.underline = root.underline
            return f
        }
        color: root.pal.tone(root.hoverTone !== "" && root.hovered ? root.hoverTone : root.tone)
        opacity: root.down ? Theme.pressedOpacity
               : root.hovered && root.hoverTone === "" ? Theme.hoverOpacity : 1

        Icon {
            objectName: "buttonGlyph"
            anchors.verticalCenter: parent.verticalCenter
            visible: root.glyph !== ""
            pal: root.pal
            name: root.glyph
            size: 12
            color: parent.color
        }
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
