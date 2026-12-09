// The reader's top bar, 54 px: Back, then "Title · Chapter N" on one
// baseline, then the layout buttons, 6 px after them View (its menu below
// it), and 10 px after View the zoom group, 14 px from the right edge.
// The title block takes the width between; the title elides, the chapter
// text never does. A 1 px sunk2 line closes the bar at its bottom edge.
// Tab order: Back, the layouts, View, Zoom out, Zoom in. Later slices
// add Prev, Next and fullscreen.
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
    readonly property Item backButton: back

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

    ReaderBarButton {
        id: back

        objectName: "readerBack"
        x: 14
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

        objectName: "readerTitleBlock"
        x: back.x + back.width + 6
        width: Math.max(0, layouts.x - 6 - x)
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
    // while its menu is open. Click, Space, Return and Enter open it.
    ReaderBarButton {
        id: view

        readonly property bool menuOpen: viewMenu.visible

        objectName: "readerView"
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
            Accessible.ignored: true
        }
    }

    ReaderZoom {
        id: zoom

        x: root.width - 14 - width
        y: Math.round((root.height - 1 - height) / 2)
        vm: root.vm
        pal: root.pal
        keyTarget: root.keyTarget
    }

    ViewMenu {
        id: viewMenu

        vm: root.vm
        pal: root.pal
        keyTarget: root.keyTarget
    }
}
