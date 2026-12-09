// A settings row with a slider of whole steps (200 wide) and its value in
// Geist Mono 13 px accent, right-aligned in 24 px.
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls

SettingRow {
    id: root

    property real from: 0
    property real to: 10
    readonly property int draftValue: root.vm !== null ? Number(root.vm.values[root.settingKey]) || 0 : 0

    control: slider

    Slider {
        id: slider

        objectName: "settingSlider"
        width: 200
        pal: root.pal
        label: root.label
        from: root.from
        to: root.to
        stepSize: 1
        snapMode: T.Slider.SnapAlways
        value: root.draftValue
        Accessible.description: root.hint
        onMoved: {
            root.vm.set(root.settingKey, Math.round(slider.value))
            slider.value = Qt.binding(() => root.draftValue)
        }
    }

    Mono {
        objectName: "settingSliderValue"
        width: 24
        height: slider.height
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: Text.AlignRight
        pal: root.pal
        px: 13
        tone: "accent"
        text: String(Math.round(slider.value))
        Accessible.ignored: true
    }
}
