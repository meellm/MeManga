pragma ComponentBehavior: Bound
// The library page (App.library): the hero and new-chapter cards above the
// shelf of series (a grid or a list) with its status chips, sort, view
// switch and text filter; the first-launch screen while the library is
// empty. Ctrl+F goes to the filter. Every card and row has a menu.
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
    readonly property bool listView: library.viewMode === "list"

    // "Add manga" from the first-launch screen.
    signal addRequested()

    // The series whose "Remove series" dialog the card menu opened: focus
    // goes back to its card when the dialog closes.
    property string removeKey: ""

    // After a card menu closed: focus to the card or row of `key`, else
    // the first one shown, else the "All" chip. Nothing when an action
    // left the page or opened a dialog.
    function refocus(key, byKey) {
        if (!visible || !filled || App.dialogs.depth > 0)
            return
        const reason = byKey ? Qt.TabFocusReason : Qt.OtherFocusReason
        if (listView) {
            if (list.focusKey(key, reason))
                return
            if (list.visible && list.count > 0) {
                list.focusRow(0, reason)
                return
            }
        } else {
            if (grid.focusKey(key, reason))
                return
            if (grid.visible && grid.count > 0) {
                grid.focusCard(0, reason)
                return
            }
        }
        header.focusChip(0, reason)
    }
    function openMenu(key, anchor, x, y, fromKeyboard) {
        cardMenu.openFor(library.model.byKey(key), anchor, x, y, fromKeyboard)
    }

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
            onLinkClicked: App.addManga.openLink()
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
            sortLabel: root.library.sortLabel
            sortBy: root.library.sortBy
            sortChoices: root.library.sortChoices
            viewMode: root.library.viewMode
            onStatusPicked: key => root.library.setStatusFilter(key)
            onQueryEdited: text => root.library.setQuery(text)
            onSortPicked: key => root.library.setSort(key)
            onViewPicked: mode => root.library.setViewMode(mode)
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
            visible: root.filled && !root.library.noMatches && !root.listView
            // The grid's top in the scroller's content is the column's
            // offset plus its own place in the column.
            viewTop: scroller.contentY - (parent ? parent.y : 0) - y
            viewHeight: scroller.height
            onOpened: key => root.library.open(key)
            onMenuRequested: (key, anchor, x, y, fromKeyboard) => root.openMenu(key, anchor, x, y,
                                                                                fromKeyboard)
        }

        ShelfList {
            id: list

            objectName: "shelfList"
            width: parent ? parent.width : 0
            pal: root.pal
            model: root.library.model
            visible: root.filled && !root.library.noMatches && root.listView
            viewTop: scroller.contentY - (parent ? parent.y : 0) - y
            viewHeight: scroller.height
            onOpened: key => root.library.open(key)
            onMenuRequested: (key, anchor, x, y, fromKeyboard) => root.openMenu(key, anchor, x, y,
                                                                                fromKeyboard)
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

    Connections {
        target: App.dialogs

        function onChanged() {
            if (root.removeKey !== "" && App.dialogs.depth === 0) {
                const key = root.removeKey
                root.removeKey = ""
                Qt.callLater(root.refocus, key, true)
            }
        }
    }

    CardMenu {
        id: cardMenu

        pal: root.pal
        statuses: root.library.chips.slice(1)
        onContinueChosen: key => root.library.continueReading(key)
        onCheckChosen: key => root.library.checkSeries(key)
        onDownloadChosen: key => root.library.downloadAll(key)
        onStatusChosen: (key, status) => root.library.setStatus(key, status)
        onRemoveChosen: key => {
            root.removeKey = key
            App.removeSeries.open(key)
            if (App.dialogs.kind !== "remove")
                root.removeKey = ""
        }
        // After the model has followed the action.
        onClosed: Qt.callLater(root.refocus, cardMenu.key, cardMenu.byKey)
    }
}
