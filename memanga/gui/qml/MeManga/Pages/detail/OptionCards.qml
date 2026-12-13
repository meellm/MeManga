// The series' options under the progress card: new chapters, Kindle and
// the reader layout, in up to three columns of at least 230 px (14 px
// apart both ways). The cards of a row share the tallest one's height;
// a last row keeps one cell per card.
import QtQuick
import MeManga.Backend
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property DetailViewModel vm

    readonly property int columns: Math.max(1, Math.min(3, Math.floor((width + 14) / 244)))
    readonly property real cellWidth: (width - 14 * (columns - 1)) / columns
    readonly property var cards: [modeCard, kindleCard, layoutCard]
    readonly property int rows: Math.ceil(cards.length / columns)

    // The tallest card of `row`.
    function rowHeight(row) {
        let height = 0
        for (let i = row * columns; i < Math.min(cards.length, (row + 1) * columns); ++i)
            height = Math.max(height, cards[i].implicitHeight)
        return height
    }
    function rowY(row) {
        let y = 0
        for (let r = 0; r < row; ++r)
            y += rowHeight(r) + 14
        return y
    }
    function cellX(index) {
        return (index % columns) * (cellWidth + 14)
    }

    objectName: "optionCards"
    height: rowY(rows - 1) + rowHeight(rows - 1)

    ModeCard {
        id: modeCard

        x: root.cellX(0)
        y: root.rowY(Math.floor(0 / root.columns))
        width: root.cellWidth
        height: root.rowHeight(Math.floor(0 / root.columns))
        pal: root.pal
        vm: root.vm
    }

    KindleCard {
        id: kindleCard

        x: root.cellX(1)
        y: root.rowY(Math.floor(1 / root.columns))
        width: root.cellWidth
        height: root.rowHeight(Math.floor(1 / root.columns))
        pal: root.pal
        vm: root.vm
    }

    LayoutCard {
        id: layoutCard

        x: root.cellX(2)
        y: root.rowY(Math.floor(2 / root.columns))
        width: root.cellWidth
        height: root.rowHeight(Math.floor(2 / root.columns))
        pal: root.pal
        vm: root.vm
    }
}
