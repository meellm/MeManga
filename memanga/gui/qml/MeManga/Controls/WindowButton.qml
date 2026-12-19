pragma ComponentBehavior: Bound
// One window button of MeManga's own title bar: 44 x 54, a 13 px glyph
// in ink2. Hovered, minimise and maximise fill sunk2 and close fills red
// with a white glyph; pressed, the same fill at 80 %. Not in the Tab
// order (the system's own buttons are not); its name is said and shown
// as a tool tip under it. `systemArea`: the system owns the pointer over
// it (the maximise button on Windows, where Windows 11 shows its snap
// layouts there instead of the tool tip): hover and press come from
// `systemHovered` and `systemPressed`, and the click from the system.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.AbstractButton {
    id: root

    required property Scheme pal
    // "minimize", "maximize", "restore" or "close".
    required property string kind
    property bool systemArea: false
    property bool systemHovered: false
    property bool systemPressed: false
    readonly property bool closing: root.kind === "close"
    readonly property bool sunk: root.systemArea ? root.systemPressed : root.down
    readonly property bool lit: root.systemArea ? (root.systemHovered || root.systemPressed)
                                                : (root.hovered || root.down)
    readonly property string label: root.kind === "minimize" ? qsTr("Minimise")
                                  : root.kind === "maximize" ? qsTr("Maximise")
                                  : root.kind === "restore" ? qsTr("Restore")
                                  : qsTr("Close")

    implicitWidth: 44
    implicitHeight: 54
    padding: 0
    hoverEnabled: !root.systemArea
    focusPolicy: Qt.NoFocus
    activeFocusOnTab: false

    Accessible.role: Accessible.Button
    Accessible.name: root.label

    background: Rectangle {
        objectName: "windowButtonFill"
        visible: root.lit
        opacity: root.sunk ? 0.8 : 1
        color: root.closing ? root.pal.red : root.pal.sunk2
    }

    contentItem: Item {
        Icon {
            objectName: "windowButtonGlyph"
            anchors.centerIn: parent
            name: "window-" + root.kind
            pal: root.pal
            size: 13
            color: root.closing && root.lit ? "#FFFFFF" : root.pal.ink2
        }
    }

    // Under the button: above it would leave the window.
    Loader {
        objectName: "toolTipLoader"
        active: root.hovered && !root.systemArea

        sourceComponent: Item {
            width: root.width
            height: root.height

            Tooltip {
                pal: root.pal
                text: root.label
                visible: true
                x: Math.min((root.width - implicitWidth) / 2, root.width - implicitWidth)
                y: root.height + 6
            }
        }
    }
}
