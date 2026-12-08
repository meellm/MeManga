// A pill-shaped text button with an optional leading icon.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.Button {
    id: root

    property Scheme pal: Theme.palette
    property string variant: "quiet" // primary, ink, quiet, surface, danger, dangerSoft
    property string size: "m" // s, m, l
    property string glyph: ""
    property string toolTip: ""

    readonly property color fillColor: variant === "primary" ? pal.accent
                                     : variant === "ink" ? pal.ink
                                     : variant === "surface" ? pal.surface
                                     : variant === "danger" ? pal.red
                                     : variant === "dangerSoft" ? pal.redSoft
                                     : pal.sunk2
    readonly property color textColor: variant === "primary" || variant === "danger" ? pal.accentInk
                                     : variant === "ink" ? pal.bg
                                     : variant === "dangerSoft" ? pal.red
                                     : pal.ink

    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    topPadding: size === "s" ? 5 : size === "l" ? 11 : 8
    bottomPadding: topPadding
    leftPadding: size === "s" ? 12 : size === "l" ? 24 : 16
    rightPadding: leftPadding
    font: size === "s" ? Theme.sans(12.5, Font.DemiBold)
        : size === "l" ? Theme.sans(14, Font.DemiBold)
        : Theme.button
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
        opacity: root.down ? Theme.pressedOpacity : root.hovered ? Theme.hoverOpacity : 1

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
