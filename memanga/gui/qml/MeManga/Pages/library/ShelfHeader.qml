pragma ComponentBehavior: Bound
// The shelf's header: the "Shelf" title, the status chips, the sort and
// view tools and the text filter, wrapped like a flex row with a spacer
// before the tools: 22 px between blocks, 10 px between rows, the tools
// 12 px before the filter. When everything fits, tools and filter sit at
// the right edge; otherwise they move together to their own row (tools
// left, filter right), and when the chips do not fit beside the title
// they drop below it and wrap.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property var chips // [{key, label, count, selected, a11yName}]
    property string query
    property string sortLabel
    property string sortBy
    property var sortChoices: []
    property string viewMode: "grid"
    readonly property alias filterField: field
    readonly property alias tools: tools

    readonly property int gapX: 22
    readonly property int gapY: 10
    readonly property int toolsGap: 12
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
    // Tools and filter, which always move together.
    readonly property real trailWidth: tools.width + toolsGap + filterWidth
    readonly property real trailHeight: Math.max(tools.height, field.height)
    readonly property bool chipsBeside: heading.implicitWidth + gapX + chipsWidth <= width
    readonly property bool oneRow: chipsBeside && heading.implicitWidth + gapX + chipsWidth
                                                  + gapX + trailWidth <= width
    readonly property real firstRowHeight: Math.max(heading.height,
                                                    chipsBeside ? chipFlow.height : 0,
                                                    oneRow ? trailHeight : 0)
    readonly property real chipsBottom: chipsBeside ? firstRowHeight
                                                    : chipFlow.y + chipFlow.height
    // The top and height of the tools and filter's row.
    readonly property real trailTop: oneRow ? 0 : chipsBottom + gapY
    readonly property real trailRowHeight: oneRow ? firstRowHeight : trailHeight

    signal statusPicked(string key)
    signal queryEdited(string text)
    signal sortPicked(string key)
    signal viewPicked(string mode)

    // Focuses the chip at `index` ("All" is 0).
    function focusChip(index, reason) {
        const chip = chipRepeater.itemAt(index)
        if (chip)
            chip.forceActiveFocus(reason)
    }

    implicitHeight: oneRow ? firstRowHeight : trailTop + trailHeight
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

    ShelfTools {
        id: tools

        objectName: "shelfTools"
        x: root.oneRow ? field.x - root.toolsGap - width : 0
        y: root.trailTop + (root.trailRowHeight - height) / 2
        pal: root.pal
        sortLabel: root.sortLabel
        sortBy: root.sortBy
        sortChoices: root.sortChoices
        viewMode: root.viewMode
        onSortPicked: key => root.sortPicked(key)
        onViewPicked: mode => root.viewPicked(mode)
    }

    TextField {
        id: field

        objectName: "shelfFilter"
        x: root.width - width
        y: root.trailTop + (root.trailRowHeight - height) / 2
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
