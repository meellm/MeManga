// A thin overlay scroll bar: shown while scrolling or hovered, widening
// under the pointer. Never a tab stop; no track.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.ScrollBar {
    id: root

    property Scheme pal: Theme.palette
    readonly property real thickness: (hovered || pressed ? 10 : 6) + 4

    padding: 2
    minimumSize: 0.08
    policy: T.ScrollBar.AsNeeded
    interactive: true
    hoverEnabled: true
    focusPolicy: Qt.NoFocus
    implicitWidth: orientation === Qt.Vertical ? thickness : 0
    implicitHeight: orientation === Qt.Vertical ? 0 : thickness
    visible: size < 1.0 && policy !== T.ScrollBar.AlwaysOff

    Accessible.ignored: true

    contentItem: Rectangle {
        objectName: "scrollThumb"
        radius: root.orientation === Qt.Vertical ? width / 2 : height / 2
        color: root.pal.off
        opacity: root.pressed ? 1 : root.hovered ? 0.9 : root.active ? 0.7 : 0

        Behavior on opacity {
            NumberAnimation { duration: Theme.motion ? 300 : 0 }
        }
    }
}
