pragma ComponentBehavior: Bound
// The card of the sources the library uses: a row per domain, or one
// centred line when there is none. Radius 24, padding 6 / 20.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    required property SourcesViewModel vm
    readonly property int rowCount: rows.count
    // The widest checked text of the rows: one column for all of them.
    readonly property real checkedColumn: {
        let widest = 0
        for (let i = 0; i < rows.count; ++i) {
            const row = root.rowAt(i)
            if (row)
                widest = Math.max(widest, row.checkedWidth)
        }
        return widest
    }

    signal menuRequested(string domain, bool excluded, Item anchor, bool fromKeyboard)

    function rowAt(index): var {
        return rows.itemAt(index)
    }

    // Puts the focus back on a row's "more" button (after its menu).
    function focusMore(domain, byKey) {
        for (let i = 0; i < rows.count; ++i) {
            const row = root.rowAt(i)
            if (row && row.domain === domain) {
                row.focusMore(byKey ? Qt.TabFocusReason : Qt.OtherFocusReason)
                return true
            }
        }
        return false
    }

    radius: 24
    height: body.height + 12

    Column {
        id: body

        x: 20
        y: 6
        width: Math.max(0, root.width - 40)

        Repeater {
            id: rows

            objectName: "sourcesRows"
            model: root.vm ? root.vm.active : null

            ActiveSourceRow {
                width: body.width
                pal: root.pal
                last: index === root.rowCount - 1
                checkedColumn: root.checkedColumn
                onMenuRequested: (domain, excluded, anchor, fromKeyboard) =>
                                 root.menuRequested(domain, excluded, anchor, fromKeyboard)
            }
        }

        Item {
            visible: root.rowCount === 0
            width: body.width
            height: visible ? empty.implicitHeight + 40 : 0

            Label {
                id: empty

                objectName: "sourcesActiveEmpty"
                anchors.centerIn: parent
                width: Math.min(implicitWidth, parent.width)
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(13.5)
                text: root.vm ? root.vm.activeEmptyText : ""
            }
        }
    }
}
