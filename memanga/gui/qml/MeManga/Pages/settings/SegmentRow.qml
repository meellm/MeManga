// A settings row with a compact segmented choice (track sunk, padding 3,
// radius 14; segments 6 / 12, radius 11).
import QtQuick
import MeManga.Controls

SettingRow {
    id: root

    property var model: [] // [{ value, label }]

    control: choice

    Segmented {
        id: choice

        objectName: "settingSegments"
        pal: root.pal
        label: root.label
        compact: true
        track: "sunk"
        segmentPadH: 12
        segmentPadV: 6
        model: root.model
        value: root.vm !== null ? String(root.vm.values[root.settingKey] ?? "") : ""
        currentDescription: root.hint
        onPicked: value => root.vm.set(root.settingKey, value)
    }
}
