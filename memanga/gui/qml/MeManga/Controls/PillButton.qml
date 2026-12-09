// A pill-shaped text button with an optional leading icon and an optional
// trailing one. The size sets paddings and font; each can be overridden.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.Button {
    id: root

    property Scheme pal: Theme.palette
    property string variant: "quiet" // primary, ink, quiet, surface, danger, dangerSoft
    property string hoverVariant: "" // the variant's colours while hovered; "" keeps them
    property string fill: "" // "sunk", "sunk2" or "surface" in place of the variant's fill
    property string hoverFill: "" // the same names or "line", shown while hovered instead of a fade
    property string size: "m" // s, m, l
    property real px: 0 // text size; 0 = the size's
    property int weight: -1 // text weight; -1 = the size's
    property real sidePadding: -1 // left and right; -1 = the size's
    property real vertPadding: -1 // top and bottom; -1 = the size's
    property string glyph: ""
    property string trailingGlyph: "" // 12 px, ink2, after the text
    property string toolTip: ""

    readonly property string shownVariant: hoverVariant !== "" && hovered ? hoverVariant : variant
    readonly property bool hoverFilled: hoverFill !== "" && hovered
    readonly property color fillColor: hoverFilled && hoverFill === "sunk" ? pal.sunk
                                     : hoverFilled && hoverFill === "sunk2" ? pal.sunk2
                                     : hoverFilled && hoverFill === "surface" ? pal.surface
                                     : hoverFilled && hoverFill === "line" ? pal.line
                                     : shownVariant === variant && fill === "sunk" ? pal.sunk
                                     : shownVariant === variant && fill === "sunk2" ? pal.sunk2
                                     : shownVariant === variant && fill === "surface" ? pal.surface
                                     : shownVariant === "primary" ? pal.accent
                                     : shownVariant === "ink" ? pal.ink
                                     : shownVariant === "surface" ? pal.surface
                                     : shownVariant === "danger" ? pal.red
                                     : shownVariant === "dangerSoft" ? pal.redSoft
                                     : pal.sunk2
    readonly property color textColor: shownVariant === "primary" || shownVariant === "danger"
                                       ? pal.accentInk
                                     : shownVariant === "ink" ? pal.bg
                                     : shownVariant === "dangerSoft" ? pal.red
                                     : pal.ink
    readonly property real sizePx: size === "s" ? 12.5 : size === "l" ? 14 : 13
    readonly property int sizeWeight: Font.DemiBold

    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    topPadding: vertPadding >= 0 ? vertPadding : size === "s" ? 5 : size === "l" ? 11 : 8
    bottomPadding: topPadding
    leftPadding: sidePadding >= 0 ? sidePadding : size === "s" ? 12 : size === "l" ? 24 : 16
    rightPadding: leftPadding
    font: Theme.sans(px > 0 ? px : sizePx, weight >= 0 ? weight : sizeWeight)
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
    opacity: enabled ? 1 : Theme.disabledOpacity

    Accessible.role: Accessible.Button
    Accessible.name: text

    Keys.onReturnPressed: root.clicked()
    Keys.onEnterPressed: root.clicked()

    background: Rectangle {
        objectName: "buttonFill"
        radius: height / 2
        color: root.fillColor
        // A hover variant or fill is the hover feedback itself.
        opacity: root.down ? Theme.pressedOpacity
               : root.hovered && root.hoverVariant === "" && root.hoverFill === ""
                 ? Theme.hoverOpacity : 1

        Behavior on opacity {
            NumberAnimation { duration: Theme.durFast }
        }
    }

    contentItem: Row {
        spacing: 6

        Icon {
            anchors.verticalCenter: parent.verticalCenter
            name: root.glyph
            visible: root.glyph !== ""
            pal: root.pal
            size: 14
            color: root.textColor
        }

        Label {
            objectName: "buttonText"
            anchors.verticalCenter: parent.verticalCenter
            text: root.text
            pal: root.pal
            font: root.font
            color: root.textColor
            elide: Text.ElideRight
        }

        Icon {
            objectName: "buttonTrailingGlyph"
            anchors.verticalCenter: parent.verticalCenter
            name: root.trailingGlyph
            visible: root.trailingGlyph !== ""
            pal: root.pal
            size: 12
            tone: "ink2"
        }
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: root.height / 2
    }

    TooltipLoader {
        owner: root
        pal: root.pal
        text: root.toolTip
    }
}
