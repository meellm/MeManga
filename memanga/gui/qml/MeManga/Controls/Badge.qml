// A count pill: "soft" (tinted, tab counts) or "solid" (filled, unread
// count on a cover, optionally ringed in the page colour). Empty text
// hides it. The owner describes the count in its own accessible name.
import QtQuick
import MeManga.Theme

Item {
    id: root

    property string text: ""
    property Scheme pal: Theme.palette
    property string variant: "soft" // "soft" or "solid"
    property string tone: "accent" // "accent" or "lilac"
    property bool ring: false // solid only

    readonly property bool solid: variant === "solid"
    readonly property real pillHeight: solid ? 22 : 16

    visible: text !== ""
    implicitWidth: Math.max(pillHeight, label.implicitWidth + 12)
    implicitHeight: pillHeight
    Accessible.ignored: true

    Rectangle {
        objectName: "badgeRing"
        anchors.fill: parent
        anchors.margins: -3
        radius: height / 2
        color: root.pal.bg
        visible: root.ring && root.solid
    }

    Rectangle {
        objectName: "badgeFill"
        anchors.fill: parent
        radius: height / 2
        color: root.solid ? root.pal.tone(root.tone) : root.pal.soft(root.tone)
    }

    Mono {
        id: label

        objectName: "badgeText"
        anchors.centerIn: parent
        text: root.text
        pal: root.pal
        px: root.solid ? 11 : 10
        weight: Font.Medium
        elide: Text.ElideNone
        color: root.solid ? root.pal.accentInk : root.pal.tone(root.tone)
    }
}
