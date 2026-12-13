pragma ComponentBehavior: Bound
// The grid's language choice: one radio row per choice of
// App.sources.languageChoices ("All languages" first), its count as the
// hint at the right, the shown language checked. More than twelve rows
// scroll inside the menu.
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

Menu {
    id: root

    property var choices: [] // [{value, label, count}]
    property string current: "all"
    // Whether it was opened from the keyboard; focus then goes back with
    // a ring.
    property bool byKey: false
    readonly property real rowHeight: count > 0 && itemAt(0) ? itemAt(0).implicitHeight : 36

    signal chosen(string value)

    function openFor(anchor, fromKeyboard) {
        byKey = fromKeyboard
        const index = Math.max(0, choices.findIndex(choice => choice.value === current))
        openAt(anchor, 0, anchor.height + 4, fromKeyboard ? index : -1)
    }

    objectName: "languageMenu"
    implicitHeight: Math.min(rowsHeight, 12 * rowHeight,
                             T.Overlay.overlay ? T.Overlay.overlay.height - 32 - topPadding
                                                 - bottomPadding : Infinity)
                    + topPadding + bottomPadding

    // A fixed count: the rows are kept while the counts change.
    Instantiator {
        model: root.choices.length

        delegate: MenuItem {
            required property int index
            readonly property var choice: root.choices[index] || ({})

            objectName: "menuLanguage"
            pal: root.pal
            radio: true
            text: choice.label || ""
            hint: choice.count !== undefined ? String(choice.count) : ""
            checked: choice.value === root.current
            onTriggered: root.chosen(choice.value || "all")
        }

        onObjectAdded: (index, object) => root.insertItem(index, object)
        onObjectRemoved: (index, object) => root.removeItem(object)
    }
}
