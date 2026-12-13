pragma ComponentBehavior: Bound
// The chapter list's menu, one for the page, opened for one chapter: read,
// mark read or unread, download and send. Which items there are, their
// texts and what they do is the view model's (`menuFor`, `act`). The rows
// and the separators between them are fixed places the items fill from the
// top; an empty place takes no room and no highlight.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Menu {
    id: root

    required property ChaptersViewModel chapters
    property string num: ""
    // Whether it was opened from the keyboard; focus then goes back to the
    // row with a ring.
    property bool byKey: false
    property var entries: [] // [{id, label, enabled, separatorBefore}]

    // The most items a chapter has: read, the two marks, download or
    // retry, send.
    readonly property int places: 5

    function openFor(chapter, anchor, x, y, fromKeyboard) {
        const items = chapters.menuFor(chapter) || []
        if (items.length === 0)
            return
        num = chapter
        byKey = fromKeyboard
        entries = items
        openAt(anchor, x, y, fromKeyboard ? edgeIndex(1) : -1)
    }
    // Whether a separator goes before the item at `index`.
    function breakBefore(index) {
        return index < entries.length && entries[index].separatorBefore === true
    }

    objectName: "chapterMenu"

    MenuSeparator {
        readonly property bool used: root.breakBefore(1)

        pal: root.pal
        visible: used
        height: used ? implicitHeight : 0
    }
    MenuSeparator {
        readonly property bool used: root.breakBefore(2)

        pal: root.pal
        visible: used
        height: used ? implicitHeight : 0
    }
    MenuSeparator {
        readonly property bool used: root.breakBefore(3)

        pal: root.pal
        visible: used
        height: used ? implicitHeight : 0
    }
    MenuSeparator {
        readonly property bool used: root.breakBefore(4)

        pal: root.pal
        visible: used
        height: used ? implicitHeight : 0
    }
    Instantiator {
        model: root.places

        delegate: MenuItem {
            required property int index
            readonly property bool used: index < root.entries.length
            readonly property var entry: used ? root.entries[index] : ({})

            objectName: "chapterMenuItem"
            pal: root.pal
            text: entry.label || ""
            visible: used
            enabled: used && entry.enabled === true
            height: used ? implicitHeight : 0
            Accessible.description: enabled ? "" : App.shell.offlineNote
            onTriggered: root.chapters.act(root.num, entry.id || "")
        }

        // Between the separators: the first item, then one after each.
        onObjectAdded: (index, object) => root.insertItem(2 * index, object)
        onObjectRemoved: (index, object) => root.removeItem(object)
    }
}
