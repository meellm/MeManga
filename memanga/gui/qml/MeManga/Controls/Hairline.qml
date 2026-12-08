// A one-device-pixel line, horizontal unless vertical is set.
import QtQuick
import MeManga.Theme

Rectangle {
    property Scheme pal: Theme.palette
    property string tone: "line" // "line" or "sunk2"
    property bool vertical: false
    readonly property real thickness: Metrics.hairline(Screen.devicePixelRatio)

    color: tone === "sunk2" ? pal.sunk2 : pal.line
    implicitWidth: vertical ? thickness : 0
    implicitHeight: vertical ? 0 : thickness
    width: vertical ? thickness : implicitWidth
    height: vertical ? implicitHeight : thickness
    Accessible.ignored: true
}
