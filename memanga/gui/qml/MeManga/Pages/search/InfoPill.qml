// A pill that names a setting and opens where it is changed: a label in
// ink3, the value in DemiBold ink and a trailing mark, on sunk (sunk2
// while hovered or pressed). Click, Space, Return and Enter open it. The
// owner sets the accessible name.
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

T.AbstractButton {
    id: root

    property Scheme pal: Theme.palette
    property string label
    property string value
    property string mark: "›"
    property real markPx: 13
    property string a11yName: label

    topPadding: 7
    bottomPadding: 7
    leftPadding: 14
    rightPadding: 14
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding

    Accessible.role: Accessible.Button
    Accessible.name: a11yName

    Keys.onReturnPressed: root.clicked()
    Keys.onEnterPressed: root.clicked()

    background: Rectangle {
        objectName: "pillFill"
        radius: height / 2
        color: root.hovered || root.down ? root.pal.sunk2 : root.pal.sunk
    }

    contentItem: Row {
        spacing: 7

        Label {
            objectName: "pillLabel"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            text: root.label
            Accessible.ignored: true
        }

        Label {
            objectName: "pillValue"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            font: Theme.sans(13, Font.DemiBold)
            text: root.value
            visible: root.value !== ""
            Accessible.ignored: true
        }

        Label {
            objectName: "pillMark"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(root.markPx)
            text: root.mark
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
