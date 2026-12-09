pragma ComponentBehavior: Bound
// The series on the lists read (App.trackerImport.rows): one Tab stop.
// Up, Down, Home, End, Page Up and Page Down move the current row; Space
// ticks it and Return opens its editor. A press ticks a row (or opens a
// row without a box); a double press and the row's pencil open it. At
// least 320 high, taller when the window leaves room; beyond that it
// scrolls. A row the view-model asks for becomes current and is shown.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

ListView {
    id: root

    required property Scheme pal
    required property TrackerImportViewModel vm
    property real windowHeight: 750
    readonly property real tallest: Math.max(320, windowHeight - 430)
    readonly property string currentKey: model && currentIndex >= 0 && currentIndex < count
                                         ? (model.get(currentIndex).rowKey || "") : ""
    readonly property real pageRows: Math.max(1, Math.floor(height / 62))

    function moveTo(index) {
        if (root.count === 0)
            return
        root.currentIndex = Math.max(0, Math.min(root.count - 1, index))
        root.positionViewAtIndex(root.currentIndex, ListView.Contain)
    }

    function pressRow(index, key, hasBox) {
        root.currentIndex = index
        root.forceActiveFocus(Qt.MouseFocusReason)
        if (hasBox)
            root.vm.toggle(key)
        else
            root.vm.edit(key)
    }

    function openRow(index, key) {
        root.currentIndex = index
        root.vm.edit(key)
    }

    objectName: "importList"
    width: parent ? parent.width : 0
    height: Math.min(contentHeight, tallest)
    spacing: 2
    clip: true
    reuseItems: true
    activeFocusOnTab: true
    boundsBehavior: Flickable.StopAtBounds
    highlightMoveDuration: 0
    keyNavigationWraps: false
    model: vm ? vm.rows : null

    Accessible.role: Accessible.List
    Accessible.name: qsTr("Series on your lists")

    Keys.onSpacePressed: event => {
        if (root.currentKey !== "")
            root.vm.toggle(root.currentKey)
        event.accepted = true
    }
    Keys.onReturnPressed: root.vm.edit(root.currentKey)
    Keys.onEnterPressed: root.vm.edit(root.currentKey)
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Home)
            root.moveTo(0)
        else if (event.key === Qt.Key_End)
            root.moveTo(root.count - 1)
        else if (event.key === Qt.Key_PageUp)
            root.moveTo(root.currentIndex - root.pageRows)
        else if (event.key === Qt.Key_PageDown)
            root.moveTo(root.currentIndex + root.pageRows)
        else
            return
        event.accepted = true
    }

    Connections {
        target: root.vm

        function onCurrentKeyRequested(key) {
            const index = root.model ? root.model.rowOf(key) : -1
            if (index >= 0)
                root.moveTo(index)
        }
    }

    ScrollBar.vertical: ScrollBar {
        pal: root.pal
    }

    delegate: ImportRow {
        pal: root.pal
        current: ListView.isCurrentItem
        focused: root.activeFocus
        onRowPressed: (index, key, hasBox) => root.pressRow(index, key, hasBox)
        onRowOpened: (index, key) => root.openRow(index, key)
    }
}
