pragma ComponentBehavior: Bound
// The shelf's card menu, one for the page, opened for one series: continue
// reading (when there is a reading position), check for updates, download
// all, the reading status, and "Remove from library…" last.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Menu {
    id: root

    property string key: ""
    property string continueChapter: ""
    property string status: ""
    // Whether it was opened from the keyboard; focus then goes back with
    // a ring.
    property bool byKey: false
    property var statuses: [] // [{key, label}] in the status order

    // Continue, Check, Download all, the separator and the section.
    readonly property int firstStatusIndex: 5

    signal continueChosen(string key)
    signal checkChosen(string key)
    signal downloadChosen(string key)
    signal statusChosen(string key, string status)
    signal removeChosen(string key)

    // `row` is the series' model row (key, continueChapter, status).
    function openFor(row, anchor, x, y, fromKeyboard) {
        key = row.key || ""
        continueChapter = row.continueChapter || ""
        status = row.status || ""
        byKey = fromKeyboard
        openAt(anchor, x, y, fromKeyboard ? edgeIndex(1) : -1)
    }

    objectName: "cardMenu"

    MenuItem {
        objectName: "menuContinue"
        pal: root.pal
        text: qsTr("Continue Ch. %1").arg(root.continueChapter)
        // Hidden rows take no room and no highlight. Not `enabled: visible`:
        // the first row is chosen while the menu is still closed, and every
        // row of a closed menu reads as not visible.
        visible: root.continueChapter !== ""
        enabled: root.continueChapter !== ""
        height: visible ? implicitHeight : 0
        onTriggered: root.continueChosen(root.key)
    }
    MenuItem {
        objectName: "menuCheck"
        pal: root.pal
        text: qsTr("Check for updates")
        // Off while offline, as the other check and download actions.
        enabled: !App.shell.offline
        Accessible.description: App.shell.offlineNote
        onTriggered: root.checkChosen(root.key)
    }
    MenuItem {
        objectName: "menuDownloadAll"
        pal: root.pal
        text: qsTr("Download all")
        enabled: !App.shell.offline
        Accessible.description: App.shell.offlineNote
        onTriggered: root.downloadChosen(root.key)
    }
    MenuSeparator {
        pal: root.pal
    }
    MenuSection {
        pal: root.pal
        text: qsTr("Status")
    }
    // One radio row per status, after the section; the series' status is
    // checked. A fixed count: the rows are kept while the labels change.
    Instantiator {
        model: root.statuses.length

        delegate: MenuItem {
            required property int index
            readonly property var choice: root.statuses[index] || ({})

            objectName: "menuStatus"
            pal: root.pal
            radio: true
            text: choice.label || ""
            checked: root.status !== "" && root.status === choice.key
            onTriggered: root.statusChosen(root.key, choice.key || "")
        }

        onObjectAdded: (index, object) => root.insertItem(root.firstStatusIndex + index, object)
        onObjectRemoved: (index, object) => root.removeItem(object)
    }
    // After the status rows: they are inserted before these two.
    MenuSeparator {
        pal: root.pal
    }
    MenuItem {
        objectName: "menuRemove"
        pal: root.pal
        danger: true
        text: qsTr("Remove from library…")
        onTriggered: root.removeChosen(root.key)
    }
}
