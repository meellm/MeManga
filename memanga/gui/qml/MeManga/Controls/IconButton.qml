// An icon-only button: square (toolbars, reader bar) or round (row
// actions). `label` says what it does; it is the accessible name.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.AbstractButton {
    id: root

    property string glyph: "" // icon name (`icon` belongs to the base type)
    required property string label
    property Scheme pal: Theme.palette
    property string shape: "square" // "square" 34 x 28, or "round"
    property real diameter: 34
    property real glyphSize: 14
    property string tone: "ink2"
    property string fill: "none" // resting background: "none" or "sunk2"
    property bool selected: false
    property string toolTip: label

    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    padding: 0
    implicitWidth: shape === "round" ? diameter : 34
    implicitHeight: shape === "round" ? diameter : 28
    opacity: enabled ? 1 : 0.45

    Accessible.role: Accessible.Button
    Accessible.name: label

    // Return and Enter activate as Space does. A Keys handler accepts the
    // press first, so a platform that also maps them cannot click twice.
    Keys.onReturnPressed: root.clicked()
    Keys.onEnterPressed: root.clicked()

    background: Rectangle {
        objectName: "buttonFill"
        radius: root.shape === "round" ? height / 2 : 7
        color: root.selected || root.down ? root.pal.line
             : root.hovered ? (root.fill === "sunk2" ? root.pal.line : root.pal.sunk2)
             : root.fill === "sunk2" ? root.pal.sunk2
             : "transparent"
    }

    contentItem: Item {
        Icon {
            objectName: "buttonGlyph"
            anchors.centerIn: parent
            name: root.glyph
            pal: root.pal
            size: root.glyphSize
            color: root.selected ? root.pal.accent : root.pal.tone(root.tone)
        }
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: root.shape === "round" ? root.height / 2 : 7
    }

    TooltipLoader {
        owner: root
        pal: root.pal
        text: root.toolTip
    }
}
