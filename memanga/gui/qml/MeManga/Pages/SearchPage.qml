pragma ComponentBehavior: Bound
// The Search page (App.search), 920 px wide at most: the heading and one
// line under it, the query field with its Search button, the Sources pill,
// then the hint, the progress or the summary, and the result rows (100 px,
// 110 px apart). Results stream in while a search runs. Ctrl+F here and
// Ctrl+K anywhere put the cursor in the field. Tab: the field, Search,
// the Language and Sources pills, the recent chips or the failure links,
// then each row's Add. A recent chip puts its query in the field.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property alias scroller: scroller
    readonly property Item initialFocusItem: bar.field
    readonly property SearchViewModel search: App.search
    readonly property string phase: search.state
    // CSS clamp(40px, 5.6vw, 60px) and line-height 1.
    readonly property real headingPx: Math.max(40, Math.min(60, 0.056 * Window.width))

    function focusField() {
        if (!visible)
            return
        bar.field.forceActiveFocus(Qt.ShortcutFocusReason)
        bar.field.selectAll()
    }

    objectName: "page_search"

    Shortcut {
        sequences: ["Ctrl+F"]
        enabled: root.visible && App.dialogs.depth === 0
        onActivated: root.focusField()
    }

    Connections {
        target: root.search

        function onFocusRequested() {
            Qt.callLater(root.focusField)
        }

        function onQueryChosen(text) {
            bar.field.text = text
        }
    }

    PageScroller {
        id: scroller

        objectName: "pageScroller"
        anchors.fill: parent
        pal: root.pal
        maxWidth: 920
        spacing: 0

        Item {
            width: 1
            height: 22
        }

        // One line as high as the font size; the glyphs may reach outside.
        Item {
            objectName: "searchHeadingBox"
            width: parent ? parent.width : 0
            height: Math.round(root.headingPx)

            Heading {
                objectName: "searchHeading"
                y: (parent.height - height) / 2
                width: parent.width
                pal: root.pal
                px: root.headingPx
                spacing: -1
                text: qsTr("Search")
            }
        }

        Item {
            width: 1
            height: 10
        }

        Label {
            objectName: "searchSubLine"
            width: parent ? parent.width : 0
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(14)
            text: qsTr("One search across every source you have switched on.")
        }

        Item {
            width: 1
            height: 22
        }

        SearchBar {
            id: bar

            objectName: "searchBar"
            width: parent ? parent.width : 0
            pal: root.pal
            vm: root.search
        }

        Item {
            width: 1
            height: 14
        }

        Flow {
            id: pills

            objectName: "searchPills"
            width: parent ? parent.width : 0
            spacing: 8

            // The panel ignores presses on the pill, so a click while it
            // is open closes it here and does not reopen it.
            InfoPill {
                id: languagePill

                objectName: "languagePill"
                visible: root.search.languageAvailable
                pal: root.pal
                label: qsTr("Language")
                value: root.search.languageSummary
                mark: "▾"
                markPx: 10
                a11yName: root.search.languageName
                onClicked: languagePanel.visible ? languagePanel.close() : languagePanel.open()

                LanguagePanel {
                    id: languagePanel

                    parent: languagePill
                    pal: root.pal
                    vm: root.search
                    maxWidth: pills.width
                    returnFocusTo: languagePill
                }
            }

            InfoPill {
                objectName: "sourcesPill"
                pal: root.pal
                label: qsTr("Sources")
                value: root.search.sourcesText
                a11yName: root.search.sourcesName
                onClicked: root.search.openSources()
            }
        }

        Item {
            width: 1
            height: root.phase === "done" ? 32 : 44
        }

        SearchStatus {
            id: status

            objectName: "searchStatus"
            width: parent ? parent.width : 0
            pal: root.pal
            vm: root.search
        }

        Item {
            width: 1
            height: status.panelShown ? 14
                  : root.phase === "done" ? 12 : root.phase === "busy" ? 20 : 0
        }

        // A Repeater keeps its rows in the model's order among the column's
        // children, so a result inserted above keeps the rows below (and
        // their focus) and Tab still follows the rows on screen.
        Column {
            objectName: "searchResults"
            width: parent ? parent.width : 0
            visible: root.phase !== "idle"
            spacing: 10

            Accessible.role: Accessible.List
            Accessible.name: qsTr("Search results")

            Repeater {
                model: root.search.model

                ResultRow {
                    width: parent ? parent.width : 0
                    pal: root.pal
                }
            }
        }
    }
}
