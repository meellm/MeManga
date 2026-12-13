// The reader's top bar, 54 px: Back, then "Title · Chapter N" on one
// baseline, then "‹ Prev" and "Next ›" (each only when that chapter is
// downloaded; 6 px apart, 12 px before the layout buttons), the layout
// buttons, 6 px after them View (its menu below it), 10 px after View
// the zoom group, and 6 px after it the fullscreen button, 14 px from
// the right edge. The title block takes the width between; the title
// elides, the chapter text never does. A 1 px sunk2 line closes the bar
// at its bottom edge. Tab order: Back, Prev, Next, the layouts, View,
// Zoom out, Zoom in, Fullscreen. `menuOpen`: the View menu is open.
// While MeManga draws its own title bar this bar is the title bar: a
// drag on its empty part moves the window, a double click maximises,
// and the window buttons end it; its controls keep clear of them
// (`chrome.readerLeftInset`, `readerRightInset`). When it is the system's
// caption (Windows) the chrome is told where its controls are; the title
// block moves the window there.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property ReaderViewModel vm
    required property Scheme pal
    // The page's key item (focus after a menu opened with the pointer).
    property Item keyTarget: null
    property WindowChrome chrome: App.chrome
    readonly property Item backButton: back
    readonly property bool menuOpen: viewMenu.visible

    objectName: "readerTopBar"
    implicitHeight: 54
    color: pal.bg

    Rectangle {
        objectName: "readerTopBarLine"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 1
        color: root.pal.sunk2
    }

    // Under every control of the bar.
    DragArea {
        objectName: "readerDrag"
        chrome: root.chrome
    }

    ReaderBarButton {
        id: back

        objectName: "readerBack"
        x: 14 + root.chrome.readerLeftInset
        y: Math.round((root.height - 1 - height) / 2)
        vm: root.vm
        pal: root.pal
        text: qsTr("Back")
        glyph: "chevron-left"
        toolTip: qsTr("Back to series (Esc)")
        Accessible.name: qsTr("Back to series")
        onClicked: root.vm.back()
    }

    // The title block: fills the rest of the bar, 6 px side padding.
    T.Control {
        id: titleBlock

        readonly property real end: previous.visible ? previous.x - 6
                                    : next.visible ? next.x - 6 : layouts.x - 6

        objectName: "readerTitleBlock"
        x: back.x + back.width + 6
        width: Math.max(0, end - x)
        height: root.height - 1
        hoverEnabled: true
        focusPolicy: Qt.NoFocus
        leftPadding: 6
        rightPadding: 6
        clip: true

        Accessible.role: Accessible.StaticText
        Accessible.name: root.vm.titleTip

        contentItem: Item {
            Label {
                id: title

                objectName: "readerTitle"
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth,
                                Math.max(0, parent.width - 8 - chapter.implicitWidth))
                pal: root.pal
                text: root.vm.title
                font: Theme.sans(14.5, Font.DemiBold)
                tone: "ink"
                Accessible.ignored: true
            }
            Label {
                id: chapter

                objectName: "readerChapter"
                x: title.width + 8
                anchors.baseline: title.baseline
                pal: root.pal
                text: "· " + root.vm.chapterText
                font: Theme.sans(13)
                tone: "ink3"
                elide: Text.ElideNone
                Accessible.ignored: true
            }
        }

        TooltipLoader {
            owner: titleBlock
            pal: root.pal
            text: root.vm.titleTip
        }
    }

    ReaderChapterButton {
        id: previous

        objectName: "readerPrev"
        x: (next.visible ? next.x - 6 : layouts.x - 12) - width
        y: Math.round((root.height - 1 - height) / 2)
        visible: root.vm.hasPrevious
        vm: root.vm
        pal: root.pal
        text: qsTr("‹ Prev")
        toolTip: qsTr("Previous chapter (P)")
        Accessible.name: qsTr("Previous chapter")
        onClicked: root.vm.previousChapter()
    }

    ReaderChapterButton {
        id: next

        objectName: "readerNext"
        x: layouts.x - 12 - width
        y: Math.round((root.height - 1 - height) / 2)
        visible: root.vm.hasNext
        vm: root.vm
        pal: root.pal
        text: qsTr("Next ›")
        toolTip: qsTr("Next chapter (N)")
        Accessible.name: qsTr("Next chapter")
        onClicked: root.vm.nextChapter()
    }

    ReaderLayoutButtons {
        id: layouts

        x: view.x - 6 - width
        y: Math.round((root.height - 1 - height) / 2)
        width: implicitWidth
        height: implicitHeight
        vm: root.vm
        pal: root.pal
    }

    // View: DemiBold ink on sunk2 (line when hovered); ink with bg text
    // while its menu is open. Click, Space, Return and Enter open it. At
    // least 56 px wide, its text whole.
    ReaderBarButton {
        id: view

        readonly property bool menuOpen: viewMenu.visible

        objectName: "readerView"
        implicitWidth: Math.max(56, Math.ceil(contentItem.implicitWidth) + leftPadding
                                + rightPadding)
        x: zoom.x - 10 - width
        y: Math.round((root.height - 1 - height) / 2)
        vm: root.vm
        pal: root.pal
        enabled: root.vm.controlsEnabled
        text: qsTr("View")
        toolTip: qsTr("View options")
        Accessible.name: qsTr("View options")
        Accessible.role: Accessible.ButtonMenu
        onClicked: viewMenu.openFrom(view, view.visualFocus)

        background: Rectangle {
            objectName: "viewFill"
            radius: view.cornerRadius
            color: view.menuOpen ? root.pal.ink : view.hovered ? root.pal.line : root.pal.sunk2
        }

        contentItem: Label {
            objectName: "viewText"
            pal: root.pal
            text: view.text
            font: Theme.sans(13, Font.DemiBold)
            color: view.menuOpen ? root.pal.bg : root.pal.ink
            elide: Text.ElideNone
            horizontalAlignment: Text.AlignHCenter
            Accessible.ignored: true
        }
    }

    ReaderZoom {
        id: zoom

        x: fullscreen.x - 6 - width
        y: Math.round((root.height - 1 - height) / 2)
        vm: root.vm
        pal: root.pal
        keyTarget: root.keyTarget
    }

    ReaderFullscreenButton {
        id: fullscreen

        x: root.width - root.chrome.readerRightInset - 14 - width
        y: Math.round((root.height - 1 - height) / 2)
        vm: root.vm
        pal: root.pal
    }

    WindowButtons {
        id: windowButtons

        anchors.right: parent.right
        anchors.top: parent.top
        pal: root.pal
        chrome: root.chrome
    }

    BarRegions {
        objectName: "readerRegions"
        chrome: root.chrome
        bar: root
        items: [back, previous, next, layouts, view, zoom, fullscreen,
            windowButtons.minimizeButton, windowButtons.closeButton]
        maxButton: windowButtons.maximizeButton
    }

    ViewMenu {
        id: viewMenu

        vm: root.vm
        pal: root.pal
        keyTarget: root.keyTarget
    }
}
