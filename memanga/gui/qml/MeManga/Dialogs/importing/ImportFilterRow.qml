pragma ComponentBehavior: Bound
// The filter over the import list: "Title contains…" (applied 150 ms
// after the last key), then the Show, Status and Sort pills; under them
// "Showing n of m" and the links that tick or untick the rows shown.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property TrackerImportViewModel vm

    function apply() {
        root.vm.setFilter(field.text, root.vm.show, root.vm.status)
    }

    width: parent ? parent.width : 0
    spacing: 10

    Row {
        width: parent.width
        spacing: 8

        TextField {
            id: field

            objectName: "importFilter"
            width: Math.max(120, parent.width - show.width - status.width - sort.width
                                 - 3 * parent.spacing)
            pal: root.pal
            label: qsTr("Filter by title")
            placeholderText: qsTr("Title contains…")
            clearable: true
            text: root.vm.filterText
            onTextEdited: pause.restart()
            onTextChanged: {
                if (text === "" && root.vm.filterText !== "")
                    pause.restart()
            }
        }

        ChoiceMenu {
            id: show

            objectName: "importShow"
            anchors.verticalCenter: field.verticalCenter
            pal: root.pal
            name: qsTr("Show")
            choices: root.vm.showChoices
            current: root.vm.show
            onPicked: value => root.vm.setFilter(field.text, value, root.vm.status)
        }

        ChoiceMenu {
            id: status

            objectName: "importStatus"
            anchors.verticalCenter: field.verticalCenter
            pal: root.pal
            name: qsTr("Status")
            choices: root.vm.statusChoices
            current: root.vm.status
            onPicked: value => root.vm.setFilter(field.text, root.vm.show, value)
        }

        ChoiceMenu {
            id: sort

            objectName: "importSort"
            anchors.verticalCenter: field.verticalCenter
            pal: root.pal
            name: qsTr("Sort")
            choices: root.vm.sortChoices
            current: root.vm.sort
            onPicked: value => root.vm.setSort(value)
        }
    }

    Item {
        width: parent.width
        height: Math.max(showing.implicitHeight, links.implicitHeight)

        Label {
            id: showing

            objectName: "importShowing"
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(0, parent.width - links.width - 12)
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12.5)
            text: root.vm.showing
        }

        Row {
            id: links

            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: 14

            LinkButton {
                objectName: "importSelectShown"
                pal: root.pal
                px: 12.5
                text: qsTr("Select shown")
                onClicked: root.vm.selectShown()
            }

            LinkButton {
                objectName: "importUnselectShown"
                pal: root.pal
                px: 12.5
                text: qsTr("Unselect shown")
                onClicked: root.vm.unselectShown()
            }

            LinkButton {
                objectName: "importUnselectAll"
                pal: root.pal
                px: 12.5
                text: qsTr("Unselect all")
                onClicked: root.vm.unselectAll()
            }
        }
    }

    Timer {
        id: pause

        interval: 150
        onTriggered: root.apply()
    }
}
