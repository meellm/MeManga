pragma ComponentBehavior: Bound
// The library page (App.library): the hero and new-chapter cards above the
// shelf of series with its status chips and text filter; the first-launch
// screen while the library is empty. Ctrl+F goes to the filter.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property alias scroller: scroller
    // The hero's button; without the hero, focus goes to the first control.
    readonly property Item initialFocusItem: homeCards.visible ? homeCards.primaryButton : null
    readonly property LibraryViewModel library: App.library
    readonly property bool filled: !library.empty

    // "Add manga" from the first-launch screen.
    signal addRequested()

    function focusFilter() {
        const field = header.filterField
        field.forceActiveFocus(Qt.ShortcutFocusReason)
        field.selectAll()
    }

    objectName: "page_library"

    Shortcut {
        sequences: ["Ctrl+F"]
        enabled: root.visible && root.filled && App.dialogs.depth === 0
        onActivated: root.focusFilter()
    }

    PageScroller {
        id: scroller

        objectName: "pageScroller"
        anchors.fill: parent
        pal: root.pal
        maxWidth: 1280
        spacing: 0

        FirstLaunch {
            objectName: "firstLaunch"
            width: parent ? parent.width : 0
            visible: !root.filled
            pal: root.pal
            facts: root.library.facts
            onAddClicked: root.addRequested()
            onLinkClicked: root.addRequested()
            onImportClicked: App.nav.openSettings("trackers")
        }

        HomeCards {
            id: homeCards

            objectName: "homeCards"
            width: parent ? parent.width : 0
            visible: root.filled
            pal: root.pal
            hero: root.library.hero
            rows: root.library.newRows
            total: root.library.newTotal
            caughtUpText: root.library.caughtUpText
            onResumeClicked: root.library.resume()
            onOpenClicked: key => root.library.open(key)
            onGetClicked: key => root.library.getNew(key)
            onGetAllClicked: root.library.getAllNew()
            onCheckClicked: App.shell.checkNow()
        }

        Item {
            width: 1
            height: 34
            visible: root.filled
        }

        ShelfHeader {
            id: header

            objectName: "shelfHeader"
            width: parent ? parent.width : 0
            visible: root.filled
            pal: root.pal
            chips: root.library.chips
            query: root.library.query
            onStatusPicked: key => root.library.setStatusFilter(key)
            onQueryEdited: text => root.library.setQuery(text)
        }

        Item {
            width: 1
            height: 18
            visible: root.filled
        }

        ShelfGrid {
            id: grid

            objectName: "shelfGrid"
            width: parent ? parent.width : 0
            pal: root.pal
            model: root.library.model
            visible: root.filled && !root.library.noMatches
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
    }
}
