pragma ComponentBehavior: Bound
// "Scrapers updated" (App.scraperUpdates): how many scrapers the last
// update changed, the fixed ones ("In your library" for the library's
// sources) and the new sources with an "Include in search" switch each.
// Nothing to lose: a click outside, Esc, Enter and Done close it. Long
// lists scroll with the dialog body.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property ScraperUpdatesViewModel su: App.scraperUpdates
    readonly property var fixedRows: su ? su.fixed : []
    readonly property var addedRows: su ? su.added : []

    title: qsTr("Scrapers updated")
    panelWidth: 520
    titlePx: 32
    closeOnOutside: true
    initialFocusItem: doneButton

    Column {
        objectName: "scraperSummaryBody"
        width: parent ? parent.width : 0
        spacing: 16

        Label {
            objectName: "scraperSummaryText"
            width: parent.width
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(14.5)
            wrapMode: Text.WordWrap
            text: root.su ? root.su.summaryText : ""
        }

        Column {
            objectName: "scraperFixed"
            visible: root.fixedRows.length > 0
            width: parent.width
            spacing: 8

            Label {
                objectName: "scraperFixedLabel"
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12, Font.DemiBold)
                text: root.su ? root.su.fixedLabel : ""
            }

            Card {
                objectName: "scraperFixedCard"
                width: parent.width
                height: fixedList.height + 4
                radius: 16
                pal: root.pal

                Column {
                    id: fixedList

                    x: 16
                    y: 2
                    width: Math.max(0, parent.width - 32)

                    Repeater {
                        model: root.fixedRows.length

                        FixedRow {
                            required property int index
                            readonly property var row: root.fixedRows[index] || {}

                            width: fixedList.width
                            pal: root.pal
                            domain: row.domain || ""
                            note: row.note || ""
                            last: index === root.fixedRows.length - 1
                        }
                    }
                }
            }
        }

        Column {
            objectName: "scraperAdded"
            visible: root.addedRows.length > 0
            width: parent.width
            spacing: 8

            Item {
                width: parent.width
                height: Math.max(addedLabel.height, includeLabel.height)

                Label {
                    id: addedLabel

                    objectName: "scraperAddedLabel"
                    pal: root.pal
                    tone: "ink3"
                    font: Theme.sans(12, Font.DemiBold)
                    text: root.su ? root.su.addedLabel : ""
                }

                Label {
                    id: includeLabel

                    objectName: "scraperIncludeLabel"
                    x: parent.width - width
                    pal: root.pal
                    tone: "ink3"
                    font: Theme.sans(12)
                    text: qsTr("Include in search")
                }
            }

            Card {
                objectName: "scraperAddedCard"
                width: parent.width
                height: addedList.height + 4
                radius: 16
                pal: root.pal

                Column {
                    id: addedList

                    x: 16
                    y: 2
                    width: Math.max(0, parent.width - 32)

                    // A count, not the list: a changed switch keeps its row
                    // (and the focus) when the list is read again.
                    Repeater {
                        model: root.addedRows.length

                        AddedRow {
                            required property int index
                            readonly property var row: root.addedRows[index] || {}

                            width: addedList.width
                            pal: root.pal
                            domain: row.domain || ""
                            language: row.language || ""
                            included: row.on === true
                            last: index === root.addedRows.length - 1
                            onSwitched: (domain, included) => root.su.setIncluded(domain, included)
                        }
                    }
                }
            }
        }
    }

    footer: [
        PillButton {
            id: doneButton

            objectName: "scraperDone"
            pal: root.pal
            variant: "primary"
            px: 14
            weight: Font.DemiBold
            sidePadding: 26
            vertPadding: 11
            text: qsTr("Done")
            onClicked: root.accept()
        }
    ]
}
