// A filter chip with an optional count. The owner sets `selected`; the
// chip only reports clicks. A flat chip (the library shelf) has no fill
// at rest and a lighter label.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.AbstractButton {
    id: root

    property Scheme pal: Theme.palette
    property string count: "" // formatted by the owner; "" = none
    property bool selected: false
    property string a11yName: text // a full name when there is a count
    property bool flat: false

    topPadding: flat ? 6 : 7
    bottomPadding: flat ? 6 : 7
    leftPadding: flat ? 12 : 14
    rightPadding: flat ? 12 : 14
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
    opacity: enabled ? 1 : Theme.disabledOpacity

    Accessible.role: Accessible.Button
    Accessible.name: a11yName
    checkable: true
    checked: selected
    onToggled: checked = Qt.binding(() => root.selected)

    Keys.onReturnPressed: root.clicked()
    Keys.onEnterPressed: root.clicked()

    background: Rectangle {
        objectName: "chipFill"
        radius: height / 2
        color: root.selected ? root.pal.ink
             : root.flat ? (root.hovered ? root.pal.sunk : "transparent")
             : root.hovered ? root.pal.sunk2 : root.pal.sunk
    }

    contentItem: Row {
        spacing: root.flat ? 4 : 6

        Label {
            objectName: "chipText"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            text: root.text
            font: Theme.sans(13, root.selected ? Font.DemiBold
                                 : root.flat ? Font.Normal : Font.Medium)
            color: root.selected ? root.pal.bg : root.pal.ink2
            Accessible.ignored: true
        }

        Label {
            objectName: "chipCount"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            text: root.count
            visible: root.count !== ""
            font: Theme.sans(13)
            color: root.selected ? root.pal.bg : root.flat ? root.pal.ink2 : root.pal.ink3
            opacity: root.flat ? 0.65 : root.selected ? 0.7 : 1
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
