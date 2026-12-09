pragma ComponentBehavior: Bound
// The reader (App.reader): its own top bar at the top of the window, the
// MangaDex credit line when there is one, the bottom bar at the bottom
// (the place, the seek slider, go to page), and between them the body
// (the strip of pages while a chapter is open, else one message; the
// wheel, drag and pinch over it go to the view-model; a paged layout's
// end and start panels show in place of the view), with the short
// notice over the body's bottom. In fullscreen the body takes the whole
// window, the credit line is hidden and the two bars float over the
// pages (`FullscreenBars` decides when each shows; a hidden bar is
// transparent and shielded, and stays in the tab order). Built again for
// each visit; every state lives in the view-model. The page takes the
// keys (Esc leaves fullscreen, then goes back to the series) and comes
// first in the tab order, then Back. Its colours come from `pal`, never
// from Theme.palette.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

FocusScope {
    id: root

    readonly property ReaderViewModel vm: App.reader
    readonly property Scheme pal: root.vm.forceDark ? Theme.darkPalette : Theme.palette
    readonly property Item initialFocusItem: keyTarget

    objectName: "page_reader"

    Rectangle {
        objectName: "readerBackground"
        anchors.fill: parent
        color: root.pal.readerBg
    }

    // Takes the keys; first in the tab order.
    Item {
        id: keyTarget

        objectName: "readerKeys"
        anchors.fill: parent
        focus: true
        activeFocusOnTab: true
        Keys.onPressed: event => {
            event.accepted = root.vm.key(event.key, event.modifiers, event.isAutoRepeat)
        }
        Accessible.role: Accessible.Pane
        Accessible.name: root.vm.pageName
        Accessible.focusable: true
    }

    ReaderTopBar {
        id: topBar

        z: 2
        width: parent.width
        height: implicitHeight
        opacity: bars.topOn ? 1 : 0
        vm: root.vm
        pal: root.pal
        keyTarget: root.initialFocusItem

        Behavior on opacity {
            enabled: root.vm.fullscreen

            NumberAnimation {
                duration: 200
            }
        }

        BarShield {
            objectName: "topBarShield"
            active: !bars.topOn
        }
    }

    Item {
        id: credit

        objectName: "readerCredit"
        y: topBar.height
        width: parent.width
        height: visible ? 28 : 0
        visible: root.vm.creditText !== ""

        Label {
            objectName: "readerCreditText"
            anchors.fill: parent
            leftPadding: 22
            rightPadding: 22
            verticalAlignment: Text.AlignVCenter
            pal: root.pal
            text: root.vm.creditText
            font: Theme.sans(12)
            tone: "ink3"
        }
    }

    Item {
        id: body

        objectName: "readerBody"
        y: root.vm.fullscreen ? 0 : credit.y + credit.height
        width: parent.width
        height: root.vm.fullscreen ? root.height : Math.max(0, bottomBar.y - y)

        TapHandler {
            onTapped: keyTarget.forceActiveFocus(Qt.MouseFocusReason)
        }

        // Under the pages: the wheel, drag, clicks and pinch over them.
        ReaderInput {
            anchors.fill: parent
            vm: root.vm
            overflow: stripLoader.item ? (stripLoader.item as ReaderStrip).overflow : false
            zones: root.vm.clickZones
        }

        // The open chapter's pages; the message otherwise.
        Loader {
            id: stripLoader

            objectName: "readerStripLoader"
            anchors.fill: parent
            active: root.vm.state === "open" && root.vm.pageCount > 0
            sourceComponent: ReaderStrip {
                vm: root.vm
                pal: root.pal
                keyTarget: root.initialFocusItem
            }
        }

        ReaderMessage {
            visible: text !== ""
            pal: root.pal
            text: root.vm.messageText
        }

        ChapterPanel {
            objectName: "endPanelPaged"
            x: Math.round((body.width - width) / 2)
            y: Math.round((body.height - height) / 2)
            visible: root.vm.paged && root.vm.boundary === "end"
            vm: root.vm
            pal: root.pal
            keyTarget: root.initialFocusItem
            available: body.width
        }

        ChapterPanel {
            objectName: "startPanel"
            x: Math.round((body.width - width) / 2)
            y: Math.round((body.height - height) / 2)
            visible: root.vm.boundary === "start"
            start: true
            vm: root.vm
            pal: root.pal
            keyTarget: root.initialFocusItem
            available: body.width
        }
    }

    // After the body: the tab order reaches the slider and the page field
    // after the pages' controls and panels.
    ReaderBottomBar {
        id: bottomBar

        z: 2
        y: root.height - height
        width: parent.width
        height: implicitHeight
        opacity: bars.bottomOn ? 1 : 0
        vm: root.vm
        pal: root.pal
        keyTarget: root.initialFocusItem

        Behavior on opacity {
            enabled: root.vm.fullscreen

            NumberAnimation {
                duration: 200
            }
        }

        BarShield {
            objectName: "bottomBarShield"
            active: !bars.bottomOn
        }
    }

    FullscreenBars {
        id: bars

        vm: root.vm
        page: root
        topBar: topBar
        bottomBar: bottomBar
        body: body
        keyTarget: root.initialFocusItem
    }

    // Over the pages and the message: centred, 24 px above the body's
    // bottom edge (in fullscreen above a shown bottom bar, else above the
    // window's edge).
    ReaderNotice {
        z: 3
        x: Math.round((root.width - width) / 2)
        y: (root.vm.fullscreen ? (bars.bottomOn ? bottomBar.y : root.height)
                               : body.y + body.height) - 24 - height
        maxWidth: Math.max(0, body.width - 32)
        vm: root.vm
        pal: root.pal
    }
}
