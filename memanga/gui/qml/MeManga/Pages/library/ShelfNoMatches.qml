// The shelf when the status chip and the filter leave no series: one
// centred line, "Nothing on the shelf matches." and "Clear filters", with
// 48 px above and below it.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal

    signal clearClicked()

    implicitHeight: noMatchesRow.y + noMatchesRow.height + 48
    height: implicitHeight

    Row {
        id: noMatchesRow

        objectName: "shelfNoMatchesRow"
        anchors.horizontalCenter: parent.horizontalCenter
        y: 48
        spacing: 4

        Label {
            objectName: "shelfNoMatchesText"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(14)
            text: qsTr("Nothing on the shelf matches.")
        }

        LinkButton {
            objectName: "shelfClearFilters"
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            px: 14
            text: qsTr("Clear filters")
            onClicked: root.clearClicked()
        }
    }
}
