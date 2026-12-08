pragma ComponentBehavior: Bound
// The shelf's sort pill and view switch, 10 px apart. The pill opens a
// menu of the sort choices below its left edge (click, Space, Return or
// Down); a choice closes it and focus goes back to the pill.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property string sortLabel: ""
    property string sortBy: ""
    property var sortChoices: [] // [{key, label}]
    property string viewMode: "grid"
    readonly property alias sortPill: pill
    readonly property alias sortMenu: menu
    // Whether the menu was opened from the keyboard (focus goes back to
    // the pill with a ring).
    property bool openedByKey: false

    signal sortPicked(string key)
    signal viewPicked(string mode)

    function openMenu(byKey) {
        openedByKey = byKey
        menu.popup(pill, 0, pill.height + 4)
        if (byKey) {
            const index = sortChoices.findIndex(choice => choice.key === sortBy)
            menu.currentIndex = Math.max(0, index)
            const item = menu.itemAt(menu.currentIndex)
            if (item)
                item.forceActiveFocus(Qt.TabFocusReason)
        }
    }

    implicitWidth: pill.implicitWidth + 10 + view.implicitWidth
    implicitHeight: Math.max(pill.implicitHeight, view.implicitHeight)
    width: implicitWidth
    height: implicitHeight

    PillButton {
        id: pill

        objectName: "sortPill"
        anchors.verticalCenter: parent.verticalCenter
        pal: root.pal
        variant: "quiet"
        fill: "sunk"
        size: "s"
        px: 13
        vertPadding: 8
        sidePadding: 14
        trailingGlyph: "chevron-down"
        text: qsTr("Sort: %1").arg(root.sortLabel)
        Accessible.name: qsTr("Sort by, %1").arg(root.sortLabel)
        onClicked: root.openMenu(pill.visualFocus)
        Keys.onDownPressed: root.openMenu(true)
    }

    Segmented {
        id: view

        objectName: "viewSwitch"
        x: pill.width + 10
        anchors.verticalCenter: parent.verticalCenter
        pal: root.pal
        label: qsTr("View")
        compact: true
        pill: true
        track: "sunk"
        currentDescription: qsTr("Current view")
        value: root.viewMode
        model: [{ value: "grid", label: qsTr("Grid view"), glyph: "grid" },
                { value: "list", label: qsTr("List view"), glyph: "list" }]
        onPicked: mode => root.viewPicked(mode)
    }

    Menu {
        id: menu

        objectName: "sortMenu"
        pal: root.pal
        onClosed: pill.forceActiveFocus(root.openedByKey ? Qt.TabFocusReason
                                                         : Qt.OtherFocusReason)
    }

    // One radio row per choice, the current one checked.
    Instantiator {
        model: root.sortChoices

        delegate: MenuItem {
            required property var modelData

            objectName: "sortChoice"
            pal: root.pal
            radio: true
            text: modelData.label
            checked: modelData.key === root.sortBy
            onTriggered: root.sortPicked(modelData.key)
        }

        onObjectAdded: (index, object) => menu.insertItem(index, object)
        onObjectRemoved: (index, object) => menu.removeItem(object)
    }
}
