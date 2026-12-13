pragma ComponentBehavior: Bound
// A pill reading its current choice that opens a menu of the choices
// below its left edge (click, Space, Return or Down); the current choice
// has the radio dot. A pick closes the menu, the focus goes back to the
// pill and `picked` carries the choice's value. `choices` are
// [{ value, text }] or plain strings (then the value is the index).
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property string name
    property var choices: []
    property var current: ""
    readonly property int currentIndex: {
        for (let i = 0; i < choices.length; ++i) {
            if (root.valueAt(i) === root.current)
                return i
        }
        return -1
    }
    readonly property alias pill: pill
    readonly property alias menu: menu
    property bool openedByKey: false

    signal picked(var value)

    function valueAt(i) {
        const choice = root.choices[i]
        return typeof choice === "string" ? i : choice.value
    }

    function textAt(i) {
        const choice = root.choices[i]
        return typeof choice === "string" ? choice : choice.text
    }

    function openMenu(byKey) {
        root.openedByKey = byKey
        menu.openAt(pill, 0, pill.height + 4, byKey ? Math.max(0, root.currentIndex) : -1)
    }

    implicitWidth: pill.implicitWidth
    implicitHeight: pill.implicitHeight
    width: implicitWidth
    height: implicitHeight

    PillButton {
        id: pill

        objectName: root.objectName + "Pill"
        pal: root.pal
        variant: "quiet"
        fill: "sunk"
        size: "s"
        px: 12.5
        weight: Font.Medium
        vertPadding: 7
        sidePadding: 12
        trailingGlyph: "chevron-down"
        text: root.currentIndex >= 0 ? root.textAt(root.currentIndex) : ""
        Accessible.name: qsTr("%1, %2").arg(root.name).arg(pill.text)
        onClicked: root.openMenu(pill.visualFocus)
        Keys.onDownPressed: root.openMenu(true)
    }

    Menu {
        id: menu

        objectName: root.objectName + "Menu"
        pal: root.pal
        onClosed: pill.forceActiveFocus(root.openedByKey ? Qt.TabFocusReason
                                                         : Qt.OtherFocusReason)
    }

    Instantiator {
        model: root.choices.length

        delegate: MenuItem {
            required property int index

            objectName: root.objectName + "Choice_" + index
            pal: root.pal
            radio: true
            text: root.textAt(index)
            checked: index === root.currentIndex
            onTriggered: root.picked(root.valueAt(index))
        }

        onObjectAdded: (index, object) => menu.insertItem(index, object)
        onObjectRemoved: (index, object) => menu.removeItem(object)
    }
}
