// The window buttons at the right end of a bar while MeManga draws its
// own title bar (`chrome.showWindowButtons`): minimise, maximise (restore
// while maximised) and close, 44 px each, no space between them.
import QtQuick
import MeManga.Backend
import MeManga.Theme

Row {
    id: root

    required property Scheme pal
    required property WindowChrome chrome

    objectName: "windowButtons"
    visible: root.chrome.showWindowButtons
    spacing: 0

    WindowButton {
        objectName: "windowMinimize"
        pal: root.pal
        kind: "minimize"
        onClicked: root.chrome.minimize()
    }

    WindowButton {
        objectName: "windowMaximize"
        pal: root.pal
        kind: root.chrome.maximized ? "restore" : "maximize"
        onClicked: root.chrome.toggleMaximize()
    }

    WindowButton {
        objectName: "windowClose"
        pal: root.pal
        kind: "close"
        onClicked: root.chrome.close()
    }
}
