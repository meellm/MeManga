// One language in the language panel: a 16 px box (ticked: accent with a
// check) and the label, on sunk while hovered or current. The list is the
// Tab stop, so a row takes no focus of its own; a click toggles it and the
// panel stays open.
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

T.AbstractButton {
    id: root

    property Scheme pal: Theme.palette
    property string label
    property bool ticked: false
    property bool current: false

    padding: 8
    hoverEnabled: true
    focusPolicy: Qt.NoFocus
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding

    Accessible.role: Accessible.CheckBox
    Accessible.name: label
    checkable: true
    checked: ticked
    onToggled: checked = Qt.binding(() => root.ticked)

    background: Rectangle {
        objectName: "languageRowFill"
        radius: 9
        color: root.hovered || root.current ? root.pal.sunk : "transparent"
    }

    contentItem: Row {
        spacing: 10

        Rectangle {
            objectName: "languageBox"
            anchors.verticalCenter: parent.verticalCenter
            width: 16
            height: 16
            radius: 5
            border.width: 1.5
            border.color: root.ticked ? root.pal.accent : root.pal.off
            color: root.ticked ? root.pal.accent : "transparent"

            Icon {
                objectName: "languageTick"
                anchors.centerIn: parent
                visible: root.ticked
                pal: root.pal
                name: "check"
                size: 11
                color: root.pal.accentInk
            }
        }

        Label {
            objectName: "languageLabel"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            font: Theme.sans(13.5)
            text: root.label
            Accessible.ignored: true
        }
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }
}
