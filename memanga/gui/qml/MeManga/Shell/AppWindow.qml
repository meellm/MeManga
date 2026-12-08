// The main window: title bar on top, the page host below it.
import QtQuick
import MeManga.Backend
import MeManga.Theme

Window {
    id: root

    readonly property Scheme pal: Theme.palette

    objectName: "appWindow"
    visible: true
    title: App.windowTitle
    width: Metrics.windowWidth
    height: Metrics.windowHeight
    minimumWidth: Metrics.windowMinWidth
    minimumHeight: Metrics.windowMinHeight
    color: pal.bg

    TitleBar {
        id: titleBar
        objectName: "titleBar"
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        pal: root.pal
        chrome: App.chrome
    }

    Item {
        objectName: "pageHost"
        anchors.top: titleBar.bottom
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
    }
}
