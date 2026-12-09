// A settings row with a switch for a yes / no setting of the draft.
import QtQuick
import MeManga.Controls

SettingRow {
    id: root

    control: toggle

    Toggle {
        id: toggle

        objectName: "settingToggle"
        pal: root.pal
        label: root.label
        Accessible.description: root.hint
        checked: root.vm !== null && root.vm.values[root.settingKey] === true
        onToggled: {
            root.vm.set(root.settingKey, toggle.checked)
            toggle.checked = Qt.binding(() => root.vm !== null
                                              && root.vm.values[root.settingKey] === true)
        }
    }
}
