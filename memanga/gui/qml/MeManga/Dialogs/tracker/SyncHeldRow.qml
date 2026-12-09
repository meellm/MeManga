// One held update of a Sync now review: what ticking it agrees to, shown
// whole (13.5 px ink2), then its own tick box, or, while its condition is
// not met, the reason (12.5 px ink3) in its place. Every tick starts
// unticked.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property TrackerSyncFlow sync
    property var row: ({})
    readonly property Item box: tick.visible ? tick : null

    width: parent ? parent.width : 0
    spacing: 6

    Label {
        objectName: "syncHeldStatement"
        width: parent.width
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(13.5)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        textFormat: Text.PlainText
        text: root.row.statement || ""
        Accessible.ignored: true
    }

    CheckBox {
        id: tick

        objectName: "syncHeldBox"
        visible: !root.row.need
        width: Math.min(implicitWidth, parent.width)
        pal: root.pal
        text: root.row.boxText || ""
        checked: root.row.ticked === true
        Accessible.name: root.row.boxName || ""
        Accessible.description: root.row.statement || ""
        onToggled: {
            root.sync.setHeld(root.row.key || "", tick.checked)
            // The flow decides: the box follows it again.
            tick.checked = Qt.binding(() => root.row.ticked === true)
        }
    }

    Label {
        objectName: "syncHeldNeed"
        visible: !tick.visible
        width: parent.width
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.row.need || ""
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }
}
