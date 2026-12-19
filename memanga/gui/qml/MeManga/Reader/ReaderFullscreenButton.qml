// The top bar's fullscreen button: 34 x 28, radius 7, a 14 px ink2
// glyph ("fullscreen", "fullscreen-exit" while on) on a sunk2 fill when
// hovered or down, else a line fill while on. F and F11 do the same. It
// keeps the bar buttons' key rule and is enabled in every state.
import QtQuick
import MeManga.Backend
import MeManga.Controls

ReaderBarButton {
    id: root

    readonly property bool on: root.vm.fullscreen

    objectName: "readerFullscreen"
    implicitWidth: 34
    implicitHeight: 28
    topPadding: 0
    bottomPadding: 0
    leftPadding: 0
    rightPadding: 0
    cornerRadius: 7
    glyph: root.on ? "fullscreen-exit" : "fullscreen"
    toolTip: root.on ? qsTr("Leave fullscreen (F)") : qsTr("Fullscreen (F)")
    Accessible.name: qsTr("Fullscreen")
    checkable: true
    checked: root.on
    onToggled: checked = Qt.binding(() => root.on)
    onClicked: root.vm.toggleFullscreen()

    background: Rectangle {
        objectName: "fullscreenFill"
        radius: root.cornerRadius
        color: root.hovered || root.down ? root.pal.sunk2
               : root.on ? root.pal.line : "transparent"
    }

    contentItem: Item {
        Icon {
            objectName: "fullscreenGlyph"
            anchors.centerIn: parent
            pal: root.pal
            name: root.glyph
            size: 14
            color: root.pal.ink2
        }
    }
}
