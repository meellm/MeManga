// The title bar: the wordmark, then (later) tabs, status and actions.
import QtQuick
import MeManga.Backend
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

    Text {
        objectName: "brand"
        // The product name; not translated.
        text: "MeManga"
        font: Theme.brand
        color: root.pal.ink
        x: Metrics.titleBarPadLeft + root.chrome.leftInset
        anchors.verticalCenter: parent.verticalCenter
        renderType: Text.NativeRendering
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }
}
