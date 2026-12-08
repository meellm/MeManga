pragma ComponentBehavior: Bound
// A rounded card with the theme's elevation: shadow layers below the fill
// in light mode, a faint top highlight in dark mode. Children go into the
// padded body.
import QtQuick
import MeManga.Theme

Item {
    id: root

    property Scheme pal: Theme.palette
    property real radius: Metrics.radiusCardL
    property string fill: "surface" // "surface", "sunk", "sunk2" or "bg"
    property string elevation: fill === "surface" ? "card" : "none"
    property real padding: 0
    default property alias content: body.data

    implicitWidth: body.childrenRect.width + 2 * padding
    implicitHeight: body.childrenRect.height + 2 * padding

    Repeater {
        model: root.pal.shadowLayers(root.elevation)

        Shadow {
            required property var modelData

            width: root.width
            height: root.height
            radius: root.radius
            blur: modelData.blur
            spread: modelData.spread
            offsetY: modelData.y
            shadowColor: modelData.color
        }
    }

    Rectangle {
        objectName: "cardFill"
        anchors.fill: parent
        radius: root.radius
        antialiasing: true
        color: root.fill === "sunk" ? root.pal.sunk
             : root.fill === "sunk2" ? root.pal.sunk2
             : root.fill === "bg" ? root.pal.bg
             : root.pal.surface
    }

    Rectangle {
        objectName: "cardHighlight"
        x: root.radius
        width: parent.width - 2 * root.radius
        height: Metrics.hairline(Screen.devicePixelRatio)
        color: root.pal.topHighlight
        visible: root.elevation === "card" && root.pal.dark
    }

    Item {
        id: body

        anchors.fill: parent
        anchors.margins: root.padding
    }
}
