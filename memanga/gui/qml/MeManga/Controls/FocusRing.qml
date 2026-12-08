// The keyboard focus ring: 2 px accent ring, 2 px outside the control.
// A child of the control (not its background), so it never changes the
// control's size.
import QtQuick
import MeManga.Theme

Rectangle {
    property Scheme pal: Theme.palette
    property bool active: false
    property real cornerRadius: 0 // radius of the control it surrounds

    objectName: "focusRing"
    anchors.fill: parent
    anchors.margins: -4
    color: "transparent"
    border.width: 2
    border.color: pal.accent
    radius: cornerRadius + 4
    visible: active
    Accessible.ignored: true
}
