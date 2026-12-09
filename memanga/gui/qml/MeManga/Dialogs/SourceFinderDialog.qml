pragma ComponentBehavior: Bound
// "Find a source" (App.editSeries.finder), on top of "Edit series": one
// search over the enabled sources per press of Search (or Enter in the
// field), the results per source, and the one the user picks. Nothing is
// searched on opening and nothing is picked for the user. The view model
// closes the dialog when a result is taken.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property SourceFinderViewModel vm: App.editSeries.finder

    title: qsTr("Find a source")
    panelWidth: 560
    titlePx: 32
    primaryEnabled: false
    initialFocusItem: query

    Column {
        objectName: "finderBody"
        width: parent ? parent.width : 0
        spacing: 12

        Item {
            width: parent.width
            height: Math.max(query.height, action.height)

            TextField {
                id: query

                objectName: "finderQuery"
                width: parent.width - action.width - 8
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                label: qsTr("Search for")
                shape: "field"
                size: "m"
                fill: "surface"
                font: Theme.sans(14)
                Component.onCompleted: text = root.vm.query
                onTextEdited: root.vm.setQuery(text)
                Keys.onReturnPressed: root.vm.search()
                Keys.onEnterPressed: root.vm.search()
            }

            PillButton {
                id: action

                objectName: root.vm.running ? "finderStop" : "finderSearch"
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                variant: root.vm.running ? "quiet" : "primary"
                fill: root.vm.running ? "sunk2" : ""
                px: 14
                weight: Font.DemiBold
                sidePadding: 20
                vertPadding: 11
                text: root.vm.running ? qsTr("Stop") : qsTr("Search")
                onClicked: root.vm.running ? root.vm.stop() : root.vm.search()
            }
        }

        Label {
            objectName: "finderProgress"
            width: parent.width
            visible: text !== ""
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12.5)
            wrapMode: Text.WordWrap
            text: root.vm.progressText
        }

        ListView {
            id: list

            objectName: "finderResults"
            width: parent.width
            height: Math.min(contentHeight, 280)
            // The model's count: the view's own `count` is announced only
            // when it lays out, so a Tab right after the rows arrive would
            // pass a list still hidden.
            visible: root.vm.results.count > 0
            model: root.vm.results
            spacing: 3
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            keyNavigationEnabled: true
            activeFocusOnTab: true
            currentIndex: -1

            Accessible.role: Accessible.List
            Accessible.name: qsTr("Search results")

            onActiveFocusChanged: {
                if (activeFocus && currentIndex < 0 && count > 0)
                    currentIndex = 0
            }

            Keys.onPressed: event => {
                if (event.key !== Qt.Key_Space && event.key !== Qt.Key_Return
                        && event.key !== Qt.Key_Enter)
                    return
                event.accepted = true
                if (list.currentIndex >= 0)
                    root.vm.choose(list.currentIndex)
            }

            delegate: FoundRow {
                required property int index

                objectName: "foundRow"
                width: ListView.view ? ListView.view.width : 0
                pal: root.pal
                current: ListView.isCurrentItem && list.activeFocus
                onClicked: root.vm.choose(index)
            }

            T.ScrollBar.vertical: ScrollBar {
                pal: root.pal
            }
        }

        Label {
            objectName: "finderMessage"
            width: parent.width
            visible: text !== ""
            pal: root.pal
            tone: root.vm.refused ? "red" : "ink2"
            font: Theme.sans(13)
            wrapMode: Text.WordWrap
            text: root.vm.message
            Accessible.role: Accessible.AlertMessage
        }
    }

    footer: [
        PillButton {
            objectName: "finderCancel"
            pal: root.pal
            fill: "sunk2"
            px: 14
            weight: Font.Medium
            sidePadding: 20
            vertPadding: 11
            text: qsTr("Cancel")
            onClicked: root.close()
        }
    ]
}
