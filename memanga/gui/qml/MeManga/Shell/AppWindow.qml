// The main window: title bar on top (not in the reader, which has its own
// bar), the page host below it, dialogs and toasts above both, and the
// global shortcuts and the mouse's Back button (off while a dialog is
// open; Ctrl is Command on macOS).
// A close goes through App.closeFlow, which asks, saves and waits first;
// after a question or a wait it closes the window again. While MeManga
// draws its own frame (`App.chrome.frameless`, fixed for the run) the window has no
// system frame: a 1 px line marks its edge and the resize borders lie
// over the pages, both only while it is neither maximised nor fullscreen.
import QtQuick
import MeManga.Backend
import MeManga.Theme

Window {
    id: root

    readonly property Scheme pal: Theme.palette
    readonly property bool shortcutsOn: App.dialogs.depth === 0
    // Where the window opens; from then on it has its own place.
    readonly property WindowPlace place: App.windowPlace

    // "Add manga", Ctrl+N and the first-launch cards: the add dialog.
    signal addRequested()

    objectName: "appWindow"
    flags: App.chrome.frameless ? (Qt.Window | Qt.FramelessWindowHint) : Qt.Window
    title: App.windowTitle
    x: place ? place.x : 0
    y: place ? place.y : 0
    width: place ? place.width : Metrics.windowWidth
    height: place ? place.height : Metrics.windowHeight
    visible: true
    visibility: place && place.maximized ? Window.Maximized : Window.AutomaticVisibility
    minimumWidth: Metrics.windowMinWidth
    minimumHeight: Metrics.windowMinHeight
    color: pal.bg

    onAddRequested: App.addManga.open()
    onClosing: close => {
        close.accepted = App.closeFlow ? App.closeFlow.request() : true
    }

    TitleBar {
        id: titleBar
        objectName: "titleBar"
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        // The reader's own bar takes the top of the window.
        visible: App.nav.page !== "reader"
        height: visible ? implicitHeight : 0
        pal: root.pal
        chrome: App.chrome
        nav: App.nav
        shell: App.shell
        onScrollKeyPressed: key => pageHost.scrollKey(key)
        onAddRequested: root.addRequested()
    }

    // Fixed under the title bar (it does not scroll with the page).
    OfflineBanner {
        id: offlineBanner

        objectName: "offlineBanner"
        anchors.top: titleBar.bottom
        anchors.left: parent.left
        anchors.right: parent.right
        pal: root.pal
        shown: App.shell.offline && App.nav.page !== "reader"
    }

    PageHost {
        id: pageHost

        objectName: "pageHost"
        anchors.top: offlineBanner.bottom
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        pal: root.pal
        nav: App.nav
        focus: true
        onAddRequested: root.addRequested()
    }

    Shortcut {
        sequences: ["Ctrl+1"]
        enabled: root.shortcutsOn
        onActivated: App.nav.go("library")
    }
    Shortcut {
        sequences: ["Ctrl+2"]
        enabled: root.shortcutsOn
        onActivated: App.nav.go("search")
    }
    Shortcut {
        sequences: ["Ctrl+3"]
        enabled: root.shortcutsOn
        onActivated: App.nav.go("downloads")
    }
    Shortcut {
        sequences: ["Ctrl+4"]
        enabled: root.shortcutsOn
        onActivated: App.nav.go("sources")
    }
    Shortcut {
        sequences: ["Ctrl+5"]
        enabled: root.shortcutsOn
        onActivated: App.nav.go("settings")
    }
    Shortcut {
        // The search page puts the cursor in its query field.
        sequences: ["Ctrl+K"]
        enabled: root.shortcutsOn
        onActivated: {
            App.nav.go("search")
            App.search.requestFocus()
        }
    }
    Shortcut {
        sequences: ["Ctrl+,"]
        enabled: root.shortcutsOn
        onActivated: App.nav.openSettings("")
    }
    Shortcut {
        // Saves the settings draft while the settings page is shown.
        sequences: [StandardKey.Save]
        enabled: root.shortcutsOn && App.nav.page === "settings"
        onActivated: App.settings.save()
    }
    Shortcut {
        sequences: ["F5", "Ctrl+R"]
        enabled: root.shortcutsOn
        onActivated: App.shell.checkNow()
    }
    Shortcut {
        sequences: ["Ctrl+N"]
        enabled: root.shortcutsOn
        onActivated: root.addRequested()
    }
    Shortcut {
        // Not StandardKey.Back: it repeats Alt+Left on Windows and Linux
        // (two equal sequences make the press ambiguous, and Shortcut then
        // never emits activated), adds Backspace on Windows and takes
        // Command+Left, the line start in text fields, on macOS.
        sequences: ["Alt+Left", "Ctrl+["]
        enabled: root.shortcutsOn && App.nav.canGoBack
        onActivated: App.nav.back()
    }
    // The mouse's Back button goes back as Alt+Left does, over the whole
    // window (the window's content item gets the press once every control
    // under it, which take the left button only, has passed it on). The
    // reader turns its pages with that button instead.
    TapHandler {
        objectName: "mouseBack"
        acceptedButtons: Qt.BackButton
        enabled: root.shortcutsOn && App.nav.canGoBack && App.nav.page !== "reader"
        onTapped: App.nav.back()
    }

    Rectangle {
        objectName: "windowEdge"
        anchors.fill: parent
        visible: App.chrome.frameless && !App.chrome.maximized && !App.chrome.fullscreen
        color: "transparent"
        border.width: 1
        border.color: root.pal.line
    }

    ResizeBorders {
        chrome: App.chrome
    }

    DialogHost {
        objectName: "dialogHost"
        anchors.fill: parent
        pal: root.pal
        dialogs: App.dialogs
    }

    FocusKeeper {
        objectName: "focusKeeper"
        dialogs: App.dialogs
    }

    ToastHost {
        objectName: "toastHost"
        anchors.fill: parent
        pal: root.pal
        toasts: App.toasts
    }
}
