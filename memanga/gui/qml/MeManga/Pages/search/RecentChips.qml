pragma ComponentBehavior: Bound
// The recent searches (vm.recent, newest first) under the idle hint: a
// "Recent" label, then one chip per query; a chip runs that search again.
// A chip's text stops at 280 px and its tooltip then gives it whole.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property SearchViewModel vm

    objectName: "recentChips"
    spacing: 10

    Label {
        objectName: "recentLabel"
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12, Font.DemiBold)
        text: qsTr("Recent")
    }

    Flow {
        width: root.width
        spacing: 8

        Accessible.role: Accessible.List
        Accessible.name: qsTr("Recent searches")

        Repeater {
            model: root.vm.recent

            T.AbstractButton {
                id: chip

                required property string modelData

                objectName: "recentChip"
                topPadding: 8
                bottomPadding: 8
                leftPadding: 16
                rightPadding: 16
                hoverEnabled: true
                focusPolicy: Qt.StrongFocus
                text: modelData
                implicitWidth: Math.min(chipText.implicitWidth, 280) + leftPadding + rightPadding
                implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding

                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Search for %1 again").arg(modelData)

                Keys.onReturnPressed: chip.clicked()
                Keys.onEnterPressed: chip.clicked()
                onClicked: root.vm.runRecent(modelData)

                background: Rectangle {
                    radius: height / 2
                    color: chip.hovered || chip.down ? root.pal.sunk2 : root.pal.sunk
                }

                contentItem: Label {
                    id: chipText

                    objectName: "recentChipText"
                    pal: root.pal
                    font: Theme.sans(13.5)
                    elide: Text.ElideRight
                    text: chip.modelData
                    Accessible.ignored: true
                }

                HoverHandler {
                    cursorShape: Qt.PointingHandCursor
                }

                FocusRing {
                    pal: root.pal
                    active: chip.visualFocus
                    cornerRadius: chip.height / 2
                }

                TooltipLoader {
                    owner: chip
                    pal: root.pal
                    text: chipText.truncated ? chip.modelData : ""
                }
            }
        }
    }
}
