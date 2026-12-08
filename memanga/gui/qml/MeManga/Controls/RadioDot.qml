// A radio mark (a drawing, not a control): ring, with a dot when checked.
import QtQuick
import MeManga.Theme

Item {
    id: root

    property Scheme pal: Theme.palette
    property bool checked: false

    implicitWidth: 14
    implicitHeight: 14
    width: 14
    height: 14
    Accessible.ignored: true

    Rectangle {
        objectName: "radioRing"
        anchors.fill: parent
        radius: 7
        color: "transparent"
        border.width: 1.5
        border.color: root.checked ? root.pal.accent : root.pal.ink3
    }

    Rectangle {
        objectName: "radioDot"
        anchors.centerIn: parent
        width: 6
        height: 6
        radius: 3
        color: root.pal.accent
        visible: root.checked
    }
}
