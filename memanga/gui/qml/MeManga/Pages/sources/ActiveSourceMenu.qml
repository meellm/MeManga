// The menu of an active source, one for the page: recheck it, and exclude
// it from search or include it again. Opened under the row's button; from
// the keyboard the first item is current.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Menu {
    id: root

    property string domain: ""
    property bool excluded: false
    // Whether it was opened from the keyboard; focus then goes back with
    // a ring.
    property bool byKey: false

    signal recheckChosen(string domain)
    signal excludeChosen(string domain, bool excluded)

    function openFor(name, isExcluded, anchor, fromKeyboard) {
        domain = name
        excluded = isExcluded
        byKey = fromKeyboard
        openAt(anchor, 0, anchor.height, fromKeyboard ? edgeIndex(1) : -1)
    }

    objectName: "sourceMenu"

    MenuItem {
        objectName: "menuRecheck"
        pal: root.pal
        text: qsTr("Recheck %1").arg(root.domain)
        enabled: !App.shell.offline
        Accessible.description: App.shell.offlineNote
        onTriggered: root.recheckChosen(root.domain)
    }
    MenuItem {
        objectName: "menuExclude"
        pal: root.pal
        text: root.excluded ? qsTr("Include in search") : qsTr("Exclude from search")
        onTriggered: root.excludeChosen(root.domain, !root.excluded)
    }
}
