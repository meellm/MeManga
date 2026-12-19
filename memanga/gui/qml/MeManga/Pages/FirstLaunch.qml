pragma ComponentBehavior: Bound
// The library page of an empty library: a welcome, three ways to add
// series, and what MeManga does with them. Used inside the page scroller.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property var facts: ({}) // LibraryViewModel.facts
    property real windowWidth: Window.width > 0 ? Window.width : Metrics.windowWidth

    readonly property real columnWidth: Math.min(width, 860)
    readonly property int cardGap: 16
    readonly property int cardColumns: Metrics.clamp(1, Math.floor((columnWidth + cardGap)
                                                                    / (230 + cardGap)), 3)
    readonly property real cardWidth: (columnWidth - (cardColumns - 1) * cardGap) / cardColumns
    readonly property var choices: [
        { title: qsTr("Just name it"), button: qsTr("Add manga"), variant: "primary",
          fill: "surface",
          text: qsTr("Type a title. MeManga picks the best source and a backup for you.") },
        { title: qsTr("Paste a link"), button: qsTr("Paste a link"), variant: "surface",
          fill: "sunk",
          text: qsTr("Have the series page open already? Paste its address and choose the sources yourself.") },
        { title: qsTr("Import a list"), button: qsTr("Import…"), variant: "surface",
          fill: "sunk",
          text: qsTr("Bring your reading list over from AniList or MyAnimeList, progress included.") }
    ]
    // The facts row: like a wrapping flex row with 28 px between items and
    // 8 px between lines. [{x, y}] per fact, then the row's height.
    readonly property var factPlaces: {
        const widths = [fact0.implicitWidth, fact1.implicitWidth, fact2.implicitWidth]
        const places = []
        let x = 0
        let y = 0
        const lineHeight = fact0.implicitHeight
        for (let i = 0; i < widths.length; ++i) {
            if (x > 0 && x + widths[i] > columnWidth) {
                x = 0
                y += lineHeight + 8
            }
            places.push({ x: x, y: y })
            x += widths[i] + 28
        }
        places.push({ x: 0, y: y + lineHeight })
        return places
    }

    signal addClicked()
    signal linkClicked()
    signal importClicked()

    // The tallest card of `index`'s row.
    function rowHeightOf(index) {
        const first = index - index % cardColumns
        let tallest = 0
        for (let i = first; i < first + cardColumns && i < cards.count; ++i) {
            const card = cards.itemAt(i)
            if (card)
                tallest = Math.max(tallest, card.implicitHeight)
        }
        return tallest
    }
    // The top of `index`'s row: the rows above it and their gaps.
    function rowTop(index) {
        let top = 0
        for (let i = 0; i + cardColumns <= index; i += cardColumns)
            top += rowHeightOf(i) + cardGap
        return top
    }
    function emitChoice(index) {
        if (index === 0)
            root.addClicked()
        else if (index === 1)
            root.linkClicked()
        else
            root.importClicked()
    }
    // The keys to the first choice's button ("Add manga"). Untyped: the
    // repeater knows its cards only as Items.
    function buttonOf(card) {
        return card.button
    }
    function focusFirst(reason) {
        const first = cards.itemAt(0)
        if (first)
            KeyFocus.give(root.buttonOf(first), reason)
    }

    objectName: "firstLaunch"
    implicitHeight: column.y + column.height + 56
    height: implicitHeight

    Item {
        id: column

        objectName: "firstLaunchColumn"
        x: (root.width - width) / 2
        y: 56
        width: root.columnWidth
        height: folder.y + folder.height

        Label {
            id: eyebrow

            objectName: "firstLaunchEyebrow"
            pal: root.pal
            tone: "accent"
            font: Theme.sans(12, Font.DemiBold)
            text: qsTr("Welcome")
        }

        Heading {
            id: headline

            objectName: "firstLaunchTitle"
            y: eyebrow.height + 10
            width: parent.width
            pal: root.pal
            px: Metrics.clamp(44, Math.round(0.07 * root.windowWidth), 72)
            spacing: -1.2
            lineHeightMode: Text.ProportionalHeight
            lineHeight: 1.0
            wrapMode: Text.Wrap
            text: qsTr("Your shelf is empty.")
        }

        Label {
            id: intro

            objectName: "firstLaunchText"
            y: headline.y + headline.height + 16
            width: Math.min(parent.width, 560)
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(16)
            lineHeightMode: Text.ProportionalHeight
            lineHeight: 1.55
            wrapMode: Text.Wrap
            text: qsTr("Add the series you follow. MeManga checks their sources for new chapters, downloads them, and keeps your place.")
        }

        Item {
            id: cardArea

            y: intro.y + intro.height + 36
            width: parent.width
            height: cards.count > 0 ? root.rowTop(cards.count - 1)
                                      + root.rowHeightOf(cards.count - 1) : 0

            Repeater {
                id: cards

                model: root.choices

                Card {
                    id: card

                    required property var modelData
                    required property int index
                    readonly property Item button: cardButton

                    objectName: "firstLaunchCard"
                    x: (index % root.cardColumns) * (root.cardWidth + root.cardGap)
                    y: root.rowTop(index)
                    width: root.cardWidth
                    height: root.rowHeightOf(index)
                    pal: root.pal
                    radius: 24
                    fill: modelData.fill
                    // The height of its content; the row's tallest sets the height.
                    implicitHeight: 22 + cardTitle.height + 8 + cardText.implicitHeight + 8 + 8
                                    + cardButton.height + 22
                    transform: Translate {
                        y: hover.hovered ? -3 : 0

                        Behavior on y {
                            NumberAnimation {
                                duration: Theme.durFast
                            }
                        }
                    }

                    HoverHandler {
                        id: hover

                        cursorShape: Qt.PointingHandCursor
                    }

                    // The whole card is the pointer target; the button
                    // on top is the keyboard target.
                    MouseArea {
                        objectName: "firstLaunchCardArea"
                        anchors.fill: parent
                        onClicked: root.emitChoice(card.index)
                    }

                    Heading {
                        id: cardTitle

                        objectName: "firstLaunchCardTitle"
                        x: 22
                        y: 22
                        width: card.width - 44
                        pal: root.pal
                        px: 26
                        text: card.modelData.title
                    }

                    Label {
                        id: cardText

                        objectName: "firstLaunchCardText"
                        x: 22
                        y: cardTitle.y + cardTitle.height + 8
                        width: card.width - 44
                        height: Math.max(implicitHeight,
                                         cardButton.y - 16 - y)
                        pal: root.pal
                        tone: "ink2"
                        font: Theme.sans(13.5)
                        lineHeightMode: Text.ProportionalHeight
                        lineHeight: 1.5
                        wrapMode: Text.Wrap
                        verticalAlignment: Text.AlignTop
                        text: card.modelData.text
                    }

                    PillButton {
                        id: cardButton

                        objectName: "firstLaunchButton"
                        x: 22
                        y: card.height - 22 - height
                        pal: root.pal
                        variant: card.modelData.variant
                        vertPadding: 9
                        sidePadding: 18
                        px: 13.5
                        text: card.modelData.button
                        onClicked: root.emitChoice(card.index)
                    }
                }
            }
        }

        Label {
            id: fact0

            objectName: "firstLaunchFact"
            x: root.factPlaces[0].x
            y: cardArea.y + cardArea.height + 30 + root.factPlaces[0].y
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            text: root.facts.sources || ""
        }

        Label {
            id: fact1

            objectName: "firstLaunchFact"
            x: root.factPlaces[1].x
            y: fact0.y - root.factPlaces[0].y + root.factPlaces[1].y
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            text: root.facts.formats || ""
        }

        Label {
            id: fact2

            objectName: "firstLaunchFact"
            x: root.factPlaces[2].x
            y: fact0.y - root.factPlaces[0].y + root.factPlaces[2].y
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            text: root.facts.kindle || ""
        }

        Label {
            id: folder

            objectName: "firstLaunchFolder"
            y: fact0.y - root.factPlaces[0].y + root.factPlaces[3].y + 8
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            wrapMode: Text.Wrap
            text: root.facts.folder || ""
        }
    }
}
