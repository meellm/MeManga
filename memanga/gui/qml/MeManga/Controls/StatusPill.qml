// One choice of a status row: a 7 px dot in the status' tone and its
// label. The selected pill is filled and bold; its width is reserved for
// the bold label, so pills keep their places when the selection moves.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.AbstractButton {
    id: root

    property Scheme pal: Theme.palette
    property string tone: "accent"
    property bool selected: false

    readonly property font labelFont: Theme.sans(13, selected ? Font.DemiBold : Font.Normal)

    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    topPadding: 7
    bottomPadding: 7
    leftPadding: 13
    rightPadding: 13
    implicitWidth: leftPadding + 7 + 7 + boldCopy.implicitWidth + rightPadding
    implicitHeight: topPadding + boldCopy.implicitHeight + bottomPadding

    Accessible.role: Accessible.RadioButton
    Accessible.name: text
    checkable: true
    checked: selected
    onToggled: checked = Qt.binding(() => root.selected)

    Keys.onReturnPressed: root.clicked()
    Keys.onEnterPressed: root.clicked()

    background: Rectangle {
        objectName: "pillFill"
        radius: height / 2
        color: root.selected ? root.pal.surface
             : root.hovered ? root.pal.sunk
             : "transparent"
    }

    contentItem: Item {
        StatusDot {
            objectName: "pillDot"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            size: 7
            tone: root.tone
        }

        Label {
            objectName: "pillText"
            x: 7 + 7
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - x
            pal: root.pal
            text: root.text
            font: root.labelFont
            tone: root.selected ? "ink" : root.hovered ? "ink2" : "ink3"
            Accessible.ignored: true
        }

        // Sets the width: the label as it is drawn when selected.
        Label {
            id: boldCopy

            visible: false
            pal: root.pal
            text: root.text
            font: Theme.sans(13, Font.DemiBold)
            Accessible.ignored: true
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
}
