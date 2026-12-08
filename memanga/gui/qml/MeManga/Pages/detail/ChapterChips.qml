pragma ComponentBehavior: Bound
// The chapter filters above the list: one flat chip per filter with its
// count, 6 px apart, wrapping when the column is narrow. Left and Right
// move between the chips.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Flow {
    id: root

    required property Scheme pal
    required property ChaptersViewModel chapters
    readonly property var chips: chapters.chips

    function focusChip(index) {
        const chip = repeater.itemAt(index)
        if (chip)
            chip.forceActiveFocus(Qt.TabFocusReason)
    }

    objectName: "chapterChips"
    spacing: 6

    Repeater {
        id: repeater

        // A fixed count: the chips are kept (and keep focus) while their
        // texts change.
        model: root.chips.length

        Chip {
            required property int index
            readonly property var chip: root.chips[index] || ({})

            objectName: "chapterChip"
            pal: root.pal
            flat: true
            text: chip.label || ""
            count: chip.count || ""
            selected: chip.selected === true
            a11yName: chip.a11yName || text
            onClicked: root.chapters.setFilter(chip.key || "all")
            Keys.onLeftPressed: root.focusChip(index - 1)
            Keys.onRightPressed: root.focusChip(index + 1)
        }
    }
}
