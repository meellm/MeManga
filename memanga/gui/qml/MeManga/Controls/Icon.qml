// One icon of the bundled set, in a theme tone or a given colour. The
// image is rendered at the exact physical pixel size by the icon provider.
import QtQuick
import MeManga.Theme

Item {
    id: root

    property string name: "" // icon file name without extension; "" draws nothing
    property Scheme pal: Theme.palette
    property string tone: "ink2"
    property color color: pal.tone(tone)
    property real size: 16

    implicitWidth: size
    implicitHeight: size
    Accessible.ignored: true

    Image {
        // 1 while the ratio is unknown (an item not yet in a window).
        readonly property real dpr: Screen.devicePixelRatio > 0 ? Screen.devicePixelRatio : 1
        readonly property int px: Math.max(1, Math.round(root.size * dpr))

        objectName: "iconImage"
        anchors.fill: parent
        source: root.name === "" ? "" : "image://icon/" + root.name + "/" + Theme.hex(root.color) + "/" + px
        smooth: true
        fillMode: Image.Stretch
    }
}
