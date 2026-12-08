// The title bar: wordmark, page tabs, the status slot, the notifications
// bell and "Add manga". Tab order follows the visual order.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property WindowChrome chrome
    required property Nav nav

    signal addRequested()
    // Page keys pressed while focus is in the bar still scroll the page.
    signal scrollKeyPressed(int key)

    implicitHeight: Metrics.titleBarHeight

    Keys.onPressed: event => {
        switch (event.key) {
        case Qt.Key_PageUp:
        case Qt.Key_PageDown:
        case Qt.Key_Home:
        case Qt.Key_End:
            root.scrollKeyPressed(event.key)
            event.accepted = true
            break
        default:
            break
        }
    }

    Rectangle {
        anchors.fill: parent
        color: root.pal.bg
    }

    Heading {
        id: brand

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

    TabBar {
        id: tabBar

        objectName: "tabBar"
        x: brand.x + brand.width + Metrics.titleBarGap
        height: parent.height
        pal: root.pal
        current: root.nav.tab
        onPicked: page => root.nav.go(page)
    }

    // Filled by the status indicator later; takes the remaining width.
    Item {
        objectName: "statusSlot"
        x: tabBar.x + tabBar.width + Metrics.titleBarGap
        width: Math.max(0, bell.x - Metrics.titleBarGap - x)
        height: parent.height
    }

    IconButton {
        id: bell

        objectName: "bellButton"
        anchors.right: addButton.left
        anchors.rightMargin: 10
        anchors.verticalCenter: parent.verticalCenter
        pal: root.pal
        shape: "round"
        diameter: 30
        glyph: "bell"
        glyphSize: 16
        label: qsTr("Notifications")
        selected: root.nav.page === "notifications"
        onClicked: root.nav.go("notifications")
    }

    PillButton {
        id: addButton

        objectName: "addButton"
        anchors.right: parent.right
        anchors.rightMargin: Metrics.titleBarPadRight + root.chrome.rightInset
        // Centred on whole pixels; a half pixel moves it down, as in the
        // design.
        y: Math.ceil((parent.height - height) / 2)
        pal: root.pal
        variant: "ink"
        size: "m"
        text: qsTr("Add manga")
        onClicked: root.addRequested()
    }
}
