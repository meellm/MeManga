// One CSS box-shadow layer for the box this item covers. Place it before
// the casting item in the same parent, with the casting item's geometry.
// The image comes from the shadow provider as a nine-slice source in
// physical pixels; it is laid out in physical pixels and scaled back.
import QtQuick
import MeManga.Theme

Item {
    id: root

    property real radius: 0
    property real blur: 0
    property real spread: 0
    property real offsetX: 0
    property real offsetY: 0
    property string shadowColor: "00000000" // hex without "#"

    // 1 while the ratio is unknown (an item not yet in a window).
    readonly property real dpr: Screen.devicePixelRatio > 0 ? Screen.devicePixelRatio : 1
    readonly property int pad: Theme.shadowPad(blur)

    Accessible.ignored: true

    BorderImage {
        id: image

        readonly property int edge: Math.max(0, (sourceSize.width - 1) / 2)

        objectName: "shadowImage"
        source: "image://shadow/" + root.radius + "/" + root.blur + "/" + root.spread + "/"
                + root.shadowColor + "/" + Math.round(root.dpr * 100)
        border.left: edge
        border.right: edge
        border.top: edge
        border.bottom: edge
        x: root.offsetX - root.spread - root.pad
        y: root.offsetY - root.spread - root.pad
        width: (root.width + 2 * (root.spread + root.pad)) * root.dpr
        height: (root.height + 2 * (root.spread + root.pad)) * root.dpr
        scale: 1 / root.dpr
        transformOrigin: Item.TopLeft
        smooth: true
        // Too small for its shadow: no shadow (the CSS one shrinks to
        // nothing as well).
        visible: status === BorderImage.Ready && width >= sourceSize.width
                 && height >= sourceSize.height
    }
}
