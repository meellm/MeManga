pragma ComponentBehavior: Bound
// The library page: the shelf of series with its status chips and text
// filter (App.library). Ctrl+F goes to the filter.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property alias scroller: scroller
    property Item initialFocusItem: null // focus then goes to the first chip
    readonly property LibraryViewModel library: App.library

    function focusFilter() {
        const field = header.filterField
        field.forceActiveFocus(Qt.ShortcutFocusReason)
        field.selectAll()
    }

    objectName: "page_library"

    Shortcut {
        sequences: ["Ctrl+F"]
        enabled: root.visible && App.dialogs.depth === 0
        onActivated: root.focusFilter()
    }

    PageScroller {
        id: scroller

        objectName: "pageScroller"
        anchors.fill: parent
        pal: root.pal
        maxWidth: 1280
        spacing: 0

        // The hero card's place (filled later, with its own bottom margin).
        Item {
            objectName: "heroSlot"
            width: parent ? parent.width : 0
            height: 0
        }

        ShelfHeader {
            id: header

            objectName: "shelfHeader"
            width: parent ? parent.width : 0
            pal: root.pal
            chips: root.library.chips
            query: root.library.query
            onStatusPicked: key => root.library.setStatusFilter(key)
            onQueryEdited: text => root.library.setQuery(text)
        }

        Item {
            width: 1
            height: 18
        }

        ShelfGrid {
            id: grid

            objectName: "shelfGrid"
            width: parent ? parent.width : 0
            pal: root.pal
            model: root.library.model
            visible: !root.library.empty && !root.library.noMatches
            // The grid's top in the scroller's content is the column's
            // offset plus its own place in the column.
            viewTop: scroller.contentY - (parent ? parent.y : 0) - y
            viewHeight: scroller.height
            onOpened: key => root.library.open(key)
        }

        Item {
            objectName: "shelfNoMatches"
            width: parent ? parent.width : 0
            height: noMatchesRow.y + noMatchesRow.height + 48
            visible: root.library.noMatches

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
                    onClicked: root.library.clearFilters()
                }
            }
        }

        Label {
            objectName: "shelfEmpty"
            width: parent ? parent.width : 0
            topPadding: 48
            bottomPadding: 48
            horizontalAlignment: Text.AlignHCenter
            visible: root.library.empty
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(14)
            text: qsTr("Your shelf is empty. Use Add manga to start.")
        }
    }
}
