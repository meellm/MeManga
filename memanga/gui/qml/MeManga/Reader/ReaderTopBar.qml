// The reader's top bar, 54 px: Back, then "Title · Chapter N" on one
// baseline, then the layout buttons 14 px from the right edge. The title
// block takes the width between; the title elides, the chapter text never
// does. A 1 px sunk2 line closes the bar at its bottom edge. Later slices
// add Prev, Next, View, zoom and fullscreen.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property ReaderViewModel vm
    required property Scheme pal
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

        x: root.width - 14 - width
        y: Math.round((root.height - 1 - height) / 2)
        width: implicitWidth
        height: implicitHeight
        vm: root.vm
        pal: root.pal
    }
}
