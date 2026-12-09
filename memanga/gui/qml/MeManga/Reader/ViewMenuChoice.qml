// A radio row of the reader's View menu: sets `option` to `value`, and is
// checked while `current` (the view-model's value) is `value`. A row of
// the other layout is hidden and takes no room and no highlight.
import QtQuick
import MeManga.Backend
import MeManga.Controls

MenuItem {
    id: root

    required property ReaderViewModel vm
    required property string option
    required property string value
    property string current: ""
    property bool shown: true

    objectName: "view_" + option + "_" + value
    radio: true
    checked: current === value
    visible: shown
    enabled: shown && vm.controlsEnabled
    height: shown ? implicitHeight : 0
    onTriggered: root.vm.setOption(root.option, root.value)
}
