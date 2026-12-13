// Over a reader bar while it is hidden in fullscreen (opacity 0): it takes
// the presses and the hover, so the bar's controls get no click and show
// no tooltip. It has no wheel handler: the wheel passes to the page.
import QtQuick

Item {
    id: root

    property bool active: false

    anchors.fill: parent
    z: 1
    visible: root.active

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
        hoverEnabled: true
    }
}
