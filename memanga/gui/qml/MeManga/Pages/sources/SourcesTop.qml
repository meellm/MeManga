// The top of the Sources page: the heading, the count line 10 px under
// it, the scraper updates card 22 px lower, then 30 px lower the "Active"
// heading with its sub-heading at the left and "Recheck all" at the
// right, bottom-aligned, and 12 px under them the card of active sources.
// One menu serves every row. Last, the heading of the grid of every
// supported source with its filter and language (SupportedHeader). Tab:
// the scraper card's buttons, Recheck all, each row's "more" button, the
// filter, the language pill, then the grid (gridStop).
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    property Scheme pal: Theme.palette
    required property SourcesViewModel vm
    // CSS clamp(40px, 5.6vw, 60px) and line-height 1.
    readonly property real headingPx: Math.max(40, Math.min(60, 0.056 * Window.width))
    readonly property alias filterField: supportedHeader.filterField
    readonly property alias gridStop: gridStop

    // Tab or Backtab reached the grid's stop: the grid takes the keys.
    signal gridEntered()

    // Tab or Backtab from the grid: on from its stop. Whether one moved.
    function leaveGrid(forward) {
        const next = gridStop.nextItemInFocusChain(forward)
        if (next)
            next.forceActiveFocus(forward ? Qt.TabFocusReason : Qt.BacktabFocusReason)
        return next !== null
    }

    spacing: 0

    // One line as high as the font size; the glyphs may reach outside.
    Item {
        width: root.width
        height: Math.round(root.headingPx)

        Heading {
            objectName: "sourcesHeading"
            y: (parent.height - height) / 2
            width: parent.width
            pal: root.pal
            px: root.headingPx
            spacing: -1
            text: qsTr("Sources")
        }
    }

    Item {
        width: 1
        height: 10
    }

    Label {
        objectName: "sourcesCounts"
        width: root.width
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(14)
        text: root.vm ? root.vm.countLine : ""
    }

    Item {
        width: 1
        height: 22
    }

    ScraperCard {
        objectName: "scraperCard"
        width: root.width
        pal: root.pal
    }

    Item {
        width: 1
        height: 30
    }

    Item {
        id: activeHead

        objectName: "sourcesActiveHead"
        width: root.width
        height: Math.max(headText.height, recheckAll.height)

        Column {
            id: headText

            y: activeHead.height - height
            width: Math.max(0, activeHead.width - recheckAll.width - 16)
            spacing: 4

            Heading {
                objectName: "sourcesActiveTitle"
                width: parent.width
                pal: root.pal
                px: 28
                text: qsTr("Active")
            }

            Label {
                objectName: "sourcesActiveSub"
                width: parent.width
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(13)
                text: qsTr("Used by manga in your library")
            }
        }

        PillButton {
            id: recheckAll

            objectName: "sourcesRecheckAll"
            x: activeHead.width - width
            y: activeHead.height - height
            pal: root.pal
            fill: "sunk2"
            px: 13
            weight: Font.Medium
            vertPadding: 7
            sidePadding: 14
            glyph: "retry"
            enabled: root.vm !== null && !root.vm.rechecking && !root.vm.activeEmpty
                     && !App.shell.offline
            text: root.vm && root.vm.rechecking ? qsTr("Rechecking…") : qsTr("Recheck all")
            Accessible.description: App.shell.offlineNote
            onClicked: root.vm.recheckAll()
        }
    }

    Item {
        width: 1
        height: 12
    }

    ActiveSourcesCard {
        id: card

        objectName: "sourcesActiveCard"
        width: root.width
        pal: root.pal
        vm: root.vm
        onMenuRequested: (domain, excluded, anchor, fromKeyboard) =>
                         menu.openFor(domain, excluded, anchor, fromKeyboard)
    }

    SupportedHeader {
        id: supportedHeader

        objectName: "supportedHeader"
        width: root.width
        pal: root.pal
        vm: root.vm
    }

    // The grid's tab stop, after the language pill. The grid holds this
    // column, so the grid itself would come before it in the focus chain,
    // and as a focus scope it would hand the keys back to the control of
    // this column focused last. Reached, the stop passes them on.
    Item {
        id: gridStop

        objectName: "sourcesGridStop"
        width: 1
        height: 0
        activeFocusOnTab: true
        Accessible.ignored: true

        onActiveFocusChanged: {
            if (activeFocus) {
                focus = false
                root.gridEntered()
            }
        }
    }

    ActiveSourceMenu {
        id: menu

        pal: root.pal
        onRecheckChosen: domain => root.vm.recheck(domain)
        onExcludeChosen: (domain, excluded) => root.vm.setExcluded(domain, excluded)
        // After the row has followed the action.
        onClosed: Qt.callLater(card.focusMore, menu.domain, menu.byKey)
    }
}
