pragma ComponentBehavior: Bound
// The facts under the read bar: a value over a label in each cell, in as
// many columns of at least 150 px as fit (22 px apart). Values and labels
// wrap at the cell's width; a row is as high as its tallest cell and rows
// are 12 px apart. With `checkable`, the last label is followed by a
// "Check now" link (on its own line when both do not fit). The cells are
// built once per count, so a refresh only changes texts and keeps the
// link's focus.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property var facts: [] // DetailViewModel.facts: [{ value, label }]
    property bool checkable: false
    property bool checking: false

    signal checkRequested()

    readonly property int count: facts.length
    readonly property int columns: Math.max(1, Math.min(count, Math.floor((width + 22) / 172)))
    readonly property real cellWidth: (width - 22 * (columns - 1)) / columns
    readonly property int rows: Math.ceil(count / columns)
    // The top of each row, then the grid's height (the last entry).
    readonly property var rowTops: layOut(cells.count, columns)

    // Row tops from the cells' heights (the arguments make the binding
    // follow the cell count and the column count).
    function layOut(built, perRow) {
        const tops = []
        let y = 0
        for (let first = 0; first < built; first += perRow) {
            tops.push(y)
            let tallest = 0
            for (let i = first; i < Math.min(built, first + perRow); i++) {
                const cell = cells.itemAt(i)
                if (cell)
                    tallest = Math.max(tallest, cell.implicitHeight)
            }
            y += tallest + 12
        }
        tops.push(tops.length > 0 ? y - 12 : 0)
        return tops
    }

    objectName: "factsGrid"
    height: rowTops[rowTops.length - 1]

    Repeater {
        id: cells

        model: root.count

        Item {
            id: cell

            required property int index
            readonly property var fact: root.facts[index] || ({})
            readonly property bool linked: index === root.count - 1 && root.checkable

            objectName: "fact_" + index
            x: (index % root.columns) * (root.cellWidth + 22)
            y: root.rowTops[Math.floor(index / root.columns)] || 0
            width: root.cellWidth
            implicitHeight: linked && !link.beside ? link.y + link.height
                                                   : label.y + label.height
            height: implicitHeight

            Label {
                id: value

                objectName: "factValue"
                width: parent.width
                pal: root.pal
                font: Theme.sans(14, Font.DemiBold)
                wrapMode: Text.Wrap
                elide: Text.ElideNone
                text: cell.fact.value || ""
            }

            Label {
                id: label

                objectName: "factLabel"
                y: value.height + 2
                width: Math.min(implicitWidth, parent.width)
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12)
                wrapMode: Text.Wrap
                elide: Text.ElideNone
                text: cell.fact.label || ""
            }

            // Beside the label on its baseline when both fit on one line,
            // else on its own line 2 px below; its padding and ring may
            // reach outside the cell.
            LinkButton {
                id: link

                readonly property bool beside: label.implicitWidth + 6 + implicitWidth <= cell.width

                objectName: cell.linked ? "checkNow" : ""
                x: beside ? label.width + 6 : 0
                y: beside ? label.y + label.baselineOffset - baselineOffset
                          : label.y + label.height + 2
                visible: cell.linked
                pal: root.pal
                px: 12
                text: root.checking ? qsTr("Checking…") : qsTr("Check now")
                enabled: !root.checking && !App.shell.offline
                Accessible.description: App.shell.offlineNote
                onClicked: root.checkRequested()
            }
        }
    }
}
