// The window buttons at the right end of a bar while MeManga draws its
// own title bar (`chrome.showWindowButtons`): minimise, maximise (restore
// while maximised) and close, 44 px each, no space between them. When the
// bar is the system's caption (`chrome.systemCaption`) the maximise button
// is the system's area and shows the hover and press the chrome reports.
import QtQuick
import MeManga.Backend
import MeManga.Theme

Row {
    id: root

    required property Scheme pal
    required property WindowChrome chrome
    readonly property Item minimizeButton: minimizeItem
    readonly property Item maximizeButton: maximizeItem
    readonly property Item closeButton: closeItem

    objectName: "windowButtons"
    visible: root.chrome.showWindowButtons
    spacing: 0

    WindowButton {
        id: minimizeItem

        objectName: "windowMinimize"
        pal: root.pal
        kind: "minimize"
        onClicked: root.chrome.minimize()
    }

    WindowButton {
        id: maximizeItem

        objectName: "windowMaximize"
        pal: root.pal
        kind: root.chrome.maximized ? "restore" : "maximize"
        systemArea: root.chrome.systemCaption
        systemHovered: root.chrome.maxHovered
        systemPressed: root.chrome.maxPressed
        onClicked: root.chrome.toggleMaximize()
    }

    WindowButton {
        id: closeItem

        objectName: "windowClose"
        pal: root.pal
        kind: "close"
        onClicked: root.chrome.close()
    }
}
