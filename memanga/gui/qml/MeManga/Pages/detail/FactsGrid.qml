pragma ComponentBehavior: Bound
// The facts under the read bar: a value over a label in each cell, in as
// many columns of at least 150 px as fit (22 px apart, rows 12 px apart).
// With `checkable`, the last label is followed by a "Check now" link (on
// its own line when both do not fit). The cells are built once per count,
// so a refresh only changes texts and keeps the link's focus.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property var facts: [] // DetailViewModel.facts: [{ value, label }]
    property bool checkable: false
    property bool checking: false
    // The last cell's height (taller when the link has its own line).
    property real lastCellHeight: cellHeight

    signal checkRequested()

    readonly property int count: facts.length
    readonly property int columns: Math.max(1, Math.min(count, Math.floor((width + 22) / 172)))
    readonly property real cellWidth: (width - 22 * (columns - 1)) / columns
    readonly property int rows: Math.ceil(count / columns)
    // One value line, 2 px, one label line.
    readonly property real cellHeight: valueProbe.implicitHeight + 2 + labelProbe.implicitHeight

    objectName: "factsGrid"
    height: rows > 0 ? (rows - 1) * (cellHeight + 12) + Math.max(cellHeight, lastCellHeight) : 0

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
            readonly property bool last: index === root.count - 1
            readonly property bool linked: last && root.checkable

            objectName: "fact_" + index
            x: (index % root.columns) * (root.cellWidth + 22)
            y: Math.floor(index / root.columns) * (root.cellHeight + 12)
            width: root.cellWidth
            height: linked && !link.beside ? link.y + link.height : root.cellHeight

            Binding {
                when: cell.last
                target: root
                property: "lastCellHeight"
                value: cell.height
            }

            Label {
                objectName: "factValue"
                width: parent.width
                pal: root.pal
                font: valueProbe.font
                text: cell.fact.value || ""
            }

            Label {
                id: label

                objectName: "factLabel"
                y: valueProbe.implicitHeight + 2
                width: Math.min(implicitWidth, parent.width)
                pal: root.pal
                tone: "ink3"
                font: labelProbe.font
                text: cell.fact.label || ""
            }

            // Beside the label on its baseline when both fit, else on its
            // own line 2 px below; its padding and ring may reach outside
            // the cell.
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
                enabled: !root.checking
                onClicked: root.checkRequested()
            }
        }
    }
}
