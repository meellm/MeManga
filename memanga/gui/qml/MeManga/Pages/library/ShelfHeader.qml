pragma ComponentBehavior: Bound
// The shelf's header: the "Shelf" title, the status chips and the text
// filter, wrapped like a flex row with a spacer before the filter: 22 px
// between blocks and 10 px between rows. When all three fit, the filter
// sits at the right edge; otherwise it drops to its own row, and when the
// chips do not fit beside the title they drop below it and wrap.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property var chips // [{key, label, count, selected, a11yName}]
    property string query
    readonly property alias filterField: field

    readonly property int gapX: 22
    readonly property int gapY: 10
    readonly property int chipSpacing: 6
    readonly property real filterWidth: Math.min(200, width)
    // The chips' width on one line.
    readonly property real chipsWidth: {
        let total = 0
        for (let i = 0; i < chipRepeater.count; ++i) {
            const chip = chipRepeater.itemAt(i)
            if (chip)
                total += chip.implicitWidth
        }
        return total + Math.max(0, chipRepeater.count - 1) * chipSpacing
    }
    readonly property bool chipsBeside: heading.implicitWidth + gapX + chipsWidth <= width
    readonly property bool oneRow: chipsBeside && heading.implicitWidth + gapX + chipsWidth
                                                  + gapX + filterWidth <= width
    readonly property real firstRowHeight: Math.max(heading.height,
                                                    chipsBeside ? chipFlow.height : 0,
                                                    oneRow ? field.height : 0)
    readonly property real chipsBottom: chipsBeside ? firstRowHeight
                                                    : chipFlow.y + chipFlow.height

    signal statusPicked(string key)
    signal queryEdited(string text)

    implicitHeight: oneRow ? firstRowHeight : field.y + field.height
    height: implicitHeight

    Heading {
        id: heading

        objectName: "shelfHeading"
        y: (root.firstRowHeight - height) / 2
        pal: root.pal
        px: 30
        text: qsTr("Shelf")
    }

    Flow {
        id: chipFlow

        objectName: "shelfChips"
        x: root.chipsBeside ? heading.implicitWidth + root.gapX : 0
        y: root.chipsBeside ? (root.firstRowHeight - height) / 2 : heading.height + root.gapY
        // Rounded up: the sum may differ from the Flow's own by a rounding
        // error, which would wrap the last chip.
        width: root.chipsBeside ? Math.ceil(root.chipsWidth) : root.width
        spacing: root.chipSpacing

        Repeater {
            id: chipRepeater

            // A fixed count: the chips are kept (and keep focus) while
            // their texts change.
            model: root.chips.length

            Chip {
                required property int index
                readonly property var chip: root.chips[index] || ({})

                objectName: "shelfChip"
                pal: root.pal
                flat: true
                text: chip.label || ""
                count: chip.count || ""
                selected: chip.selected === true
                a11yName: chip.a11yName || text
                onClicked: root.statusPicked(chip.key || "all")
            }
        }
    }

    TextField {
        id: field

        objectName: "shelfFilter"
        x: root.oneRow ? root.width - width : 0
        y: root.oneRow ? (root.firstRowHeight - height) / 2 : root.chipsBottom + root.gapY
        width: root.filterWidth
        pal: root.pal
        shape: "pill"
        size: "s"
        fill: "sunk"
        clearable: true
        label: qsTr("Filter library")
        placeholderText: qsTr("Filter library…")
        onTextChanged: if (text !== root.query) root.queryEdited(text)
        Component.onCompleted: text = root.query
    }

    // A query changed elsewhere (Clear filters) shows in the field.
    Connections {
        target: root

        function onQueryChanged() {
            if (field.text !== root.query)
                field.text = root.query
        }
    }
}
