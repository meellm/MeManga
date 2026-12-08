// A horizontal slider: 4 px track, accent fill up to a 14 px thumb. A press
// on the track jumps there. `rtl` mirrors it (right-to-left reading).
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.Slider {
    id: root

    required property string label
    property Scheme pal: Theme.palette
    property bool rtl: false

    LayoutMirroring.enabled: rtl
    LayoutMirroring.childrenInherit: true

    padding: 0
    live: true
    wheelEnabled: false
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    implicitWidth: 200
    implicitHeight: 20
    opacity: enabled ? 1 : Theme.disabledOpacity

    Accessible.role: Accessible.Slider
    Accessible.name: label

    background: Item {
        Rectangle {
            objectName: "sliderTrack"
            x: root.leftPadding
            y: root.topPadding + (root.availableHeight - height) / 2
            width: root.availableWidth
            height: 4
            radius: 2
            color: root.pal.sunk2

            // From the start edge (the right edge when mirrored) to the
            // thumb's centre.
            Rectangle {
                readonly property real centre: root.visualPosition * (root.availableWidth - 14) + 7

                objectName: "sliderFill"
                x: root.mirrored ? centre : 0
                width: root.mirrored ? parent.width - centre : centre
                height: 4
                radius: 2
                color: root.pal.accent
            }
        }
    }

    handle: Rectangle {
        objectName: "sliderThumb"
        x: root.leftPadding + root.visualPosition * (root.availableWidth - width)
        y: root.topPadding + (root.availableHeight - height) / 2
        width: 14
        height: 14
        radius: 7
        color: root.pal.accent
        scale: root.pressed ? 1.15 : 1
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: 10
    }
}
