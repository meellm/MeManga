// The title bar: wordmark, page tabs, the check status, the notifications
// bell and "Add manga". Tab order follows the visual order. While MeManga
// draws its own title bar it also moves the window (a drag on its empty
// part, a double click maximises) and ends with the window buttons, 22 px
// after "Add manga" (`chrome.rightInset`). When it is the system's caption
// (Windows) the chrome is told where its controls are; the rest of it,
// the wordmark included, moves the window.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property WindowChrome chrome
    required property Nav nav
    required property ShellViewModel shell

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

    // Under every control of the bar.
    DragArea {
        objectName: "titleDrag"
        chrome: root.chrome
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
        downloadsBadge: root.shell.downloadsBadge
        settingsDot: root.shell.settingsDirty
        onPicked: page => root.nav.go(page)
    }

    // The check status, right-aligned in the space left between the tabs
    // and the bell; hidden when too little is left.
    Item {
        objectName: "statusSlot"
        x: tabBar.x + tabBar.width + Metrics.titleBarGap
        width: Math.max(0, bell.x - Metrics.titleBarGap - x)
        height: parent.height

        StatusIndicator {
            id: status

            objectName: "statusIndicator"
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, parent.width)
            visible: parent.width >= 60
            pal: root.pal
            text: root.shell.statusText
            tone: root.shell.statusTone
            onClicked: root.shell.checkNow()
        }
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
        label: root.shell.bellLabel
        selected: root.nav.page === "notifications"
        onClicked: root.nav.go("notifications")

        // Unread notifications: an 8 px accent dot in a 2 px ring of the
        // bar colour.
        Rectangle {
            objectName: "bellDot"
            visible: root.shell.unread > 0
            width: 12
            height: 12
            radius: 6
            x: 16
            y: 2
            color: root.pal.bg
            Accessible.ignored: true

            Rectangle {
                objectName: "bellDotFill"
                anchors.centerIn: parent
                width: 8
                height: 8
                radius: 4
                color: root.pal.accent
            }
        }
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

    WindowButtons {
        id: windowButtons

        anchors.right: parent.right
        anchors.top: parent.top
        pal: root.pal
        chrome: root.chrome
    }

    BarRegions {
        objectName: "titleRegions"
        chrome: root.chrome
        bar: root
        items: [tabBar, status, bell, addButton, windowButtons.minimizeButton,
            windowButtons.closeButton]
        maxButton: windowButtons.maximizeButton
    }
}
