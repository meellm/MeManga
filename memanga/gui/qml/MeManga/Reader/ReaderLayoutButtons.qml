pragma ComponentBehavior: Bound
// The reader's three layout buttons in one surface group (radius 10, 3 px
// padding, 2 px apart): continuous scroll, single page, two-page spread.
// Each is 34 x 28 (radius 7) with a 16 px glyph; the current one has a
// line fill and an accent glyph, the others an ink2 glyph and a sunk2
// fill under the pointer. Each is a tab stop; Space, Return and Enter
// choose; other keys go to the page first (ReaderBarButton's key rule).
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property ReaderViewModel vm
    required property Scheme pal

    objectName: "readerLayouts"
    implicitWidth: row.implicitWidth + 6
    implicitHeight: row.implicitHeight + 6
    radius: 10
    color: pal.surface

    Row {
        id: row

        x: 3
        y: 3
        spacing: 2

        Repeater {
            model: [
                { mode: "continuous", glyph: "layout-continuous",
                  label: qsTr("Continuous scroll"), tip: qsTr("Continuous vertical scroll") },
                { mode: "single", glyph: "layout-single",
                  label: qsTr("Single page"), tip: qsTr("Single page at a time") },
                { mode: "double", glyph: "layout-double",
                  label: qsTr("Two-page spread"), tip: qsTr("Two-page spreads") }
            ]

            delegate: ReaderBarButton {
                id: button

                required property var modelData
                readonly property bool current: root.vm.layout === modelData.mode

                objectName: "layout_" + modelData.mode
                width: 34
                height: 28
                topPadding: 0
                bottomPadding: 0
                leftPadding: 0
                rightPadding: 0
                cornerRadius: 7
                vm: root.vm
                pal: root.pal
                enabled: root.vm.controlsEnabled
                text: modelData.label
                toolTip: modelData.tip
                Accessible.role: Accessible.RadioButton
                checkable: true
                checked: current
                Accessible.description: current ? qsTr("%1, current layout").arg(modelData.tip)
                                                 : modelData.tip
                onToggled: checked = Qt.binding(() => button.current)
                onClicked: root.vm.setLayout(modelData.mode)

                background: Rectangle {
                    objectName: "layoutFill"
                    radius: 7
                    color: button.current ? root.pal.line
                         : button.hovered ? root.pal.sunk2 : "transparent"
                }

                contentItem: Item {
                    Icon {
                        objectName: "layoutGlyph"
                        anchors.centerIn: parent
                        pal: root.pal
                        name: button.modelData.glyph
                        size: 16
                        color: button.current ? root.pal.accent : root.pal.ink2
                    }
                }
            }
        }
    }
}
