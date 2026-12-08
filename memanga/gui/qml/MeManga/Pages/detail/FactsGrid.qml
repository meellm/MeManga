pragma ComponentBehavior: Bound
// The facts under the read bar: a value over a label in each cell, in as
// many columns of at least 150 px as fit (22 px apart, rows 12 px apart).
// The cells are built once per count, so a refresh only changes texts.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property var facts: [] // DetailViewModel.facts: [{ value, label }]

    readonly property int count: facts.length
    readonly property int columns: Math.max(1, Math.min(count, Math.floor((width + 22) / 172)))
    readonly property real cellWidth: (width - 22 * (columns - 1)) / columns
    readonly property int rows: Math.ceil(count / columns)
    // One value line, 2 px, one label line.
    readonly property real cellHeight: valueProbe.implicitHeight + 2 + labelProbe.implicitHeight

    objectName: "factsGrid"
    height: rows > 0 ? rows * cellHeight + (rows - 1) * 12 : 0

    Label {
        id: valueProbe

        visible: false
        font: Theme.sans(14, Font.DemiBold)
        text: "0"
        Accessible.ignored: true
    }

    Label {
        id: labelProbe

        visible: false
        font: Theme.sans(12)
        text: "0"
        Accessible.ignored: true
    }

    Repeater {
        model: root.count

        Item {
            id: cell

            required property int index
            readonly property var fact: root.facts[index] || ({})

            objectName: "fact_" + index
            x: (index % root.columns) * (root.cellWidth + 22)
            y: Math.floor(index / root.columns) * (root.cellHeight + 12)
            width: root.cellWidth
            height: root.cellHeight

            Label {
                objectName: "factValue"
                width: parent.width
                pal: root.pal
                font: valueProbe.font
                text: cell.fact.value || ""
            }

            Label {
                objectName: "factLabel"
                y: valueProbe.implicitHeight + 2
                width: parent.width
                pal: root.pal
                tone: "ink3"
                font: labelProbe.font
                text: cell.fact.label || ""
            }
        }
    }
}
