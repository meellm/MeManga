// The title bar: the wordmark, then (later) tabs, status and actions.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property WindowChrome chrome

    implicitHeight: Metrics.titleBarHeight

    Rectangle {
        anchors.fill: parent
        color: root.pal.bg
    }

    Heading {
        objectName: "brand"
        // The product name; not translated.
        text: "MeManga"
        pal: root.pal
        px: 24
        spacing: -0.3
        elide: Text.ElideNone
        x: Metrics.titleBarPadLeft + root.chrome.leftInset
        anchors.verticalCenter: parent.verticalCenter
    }
}
