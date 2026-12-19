// The read bar: the chapters read in the accent, a 2 px gap, then the new
// chapters in a lighter accent (at least 6 px), on a sunken track. The
// bar's round ends clip the segments; their inner ends stay square.
import QtQuick
import MeManga.Theme

Item {
    id: root

    property Scheme pal: Theme.palette
    property real readFraction: 0
    property real newFraction: 0
    property string label: ""

    readonly property int readWidth: Math.round(width * Math.max(0, Math.min(1, readFraction)))
    readonly property int newX: readWidth > 0 ? readWidth + 2 : 0
    readonly property int newWidth: newFraction > 0
        ? Math.max(0, Math.min(Math.max(6, Math.round(width * newFraction)), width - newX)) : 0

    objectName: "readBar"
    height: 8

    Accessible.role: Accessible.ProgressBar
    Accessible.name: label

    Rectangle {
        objectName: "readTrack"
        anchors.fill: parent
        radius: 4
        color: root.pal.sunk2
    }

    Item {
        objectName: "readSegment"
        width: root.readWidth
        height: root.height
        visible: width > 0
        clip: true

        Rectangle {
            // Square at the right unless it fills the bar.
            width: parent.width + (root.readWidth >= root.width ? 0 : 4)
            height: parent.height
            radius: 4
            color: root.pal.accent
        }
    }

    Item {
        id: newSegment

        readonly property bool atStart: x <= 0
        readonly property bool atEnd: x + width >= root.width

        objectName: "newSegment"
        x: root.newX
        width: root.newWidth
        height: root.height
        visible: width > 0
        clip: true

        Rectangle {
            // Square on each side that does not meet a bar end.
            x: newSegment.atStart ? 0 : -4
            width: parent.width - x + (newSegment.atEnd ? 0 : 4)
            height: parent.height
            radius: 4
            color: root.pal.accent
            opacity: 0.38
        }
    }
}
