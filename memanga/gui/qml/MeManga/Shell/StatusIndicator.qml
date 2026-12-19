// The check status beside the tabs: a status dot and one line of text.
// It is also the "check now" button; `hint` says so (tooltip and
// accessible description).
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

T.AbstractButton {
    id: root

    required property Scheme pal
    property string tone: "accent" // "accent" or "amber"
    property string hint: qsTr("Check for new chapters now")

    readonly property real dotSize: 7
    readonly property real gap: 7

    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    padding: 0
    implicitWidth: dotSize + gap + label.implicitWidth
    implicitHeight: 28

    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.description: hint

    // Return and Enter click as Space does (see IconButton).
    Keys.onReturnPressed: root.clicked()
    Keys.onEnterPressed: root.clicked()

    contentItem: Item {
        StatusDot {
            id: dot

            objectName: "statusDot"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            size: root.dotSize
            tone: root.tone
        }

        Label {
            id: label

            objectName: "statusLabel"
            x: root.dotSize + root.gap
            width: Math.max(0, root.width - root.dotSize - root.gap)
            anchors.verticalCenter: parent.verticalCenter
            text: root.text
            pal: root.pal
            font: Theme.caption
            color: root.hovered || root.visualFocus ? root.pal.ink : root.pal.ink3
            elide: Text.ElideRight
            Accessible.ignored: true
        }
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: 6
    }

    TooltipLoader {
        owner: root
        pal: root.pal
        text: root.hint
    }
}
