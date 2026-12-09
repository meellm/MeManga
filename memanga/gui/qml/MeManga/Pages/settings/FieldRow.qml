// A settings row with a text field (Geist Mono 12.5 px, sunk, radius 10,
// 260 wide unless narrower room) and optional buttons after it. Typing
// changes the draft; the field takes the draft's value only when it
// differs from its text, so typing never fights a binding. A password
// field never takes text from the draft (it is not published); it is
// emptied when the draft holds no text for it any more (saved, discarded).
import QtQuick
import MeManga.Controls
import MeManga.Theme

SettingRow {
    id: root

    property real fieldWidth: 260
    property string placeholder: ""
    property bool password: false
    property bool digits: false
    property string description: hint // what assistive tools read for the field
    property alias field: input
    readonly property string draftText: {
        if (root.password)
            return ""
        const value = root.vm !== null ? root.vm.values[root.settingKey] : undefined
        return value === undefined || value === null ? "" : String(value)
    }
    readonly property bool secretSet: root.password && root.vm !== null
                                      && root.vm.values[root.settingKey + "_set"] === true
    default property alias buttons: extra.data

    function syncText() {
        if (root.password && root.secretSet)
            return
        if (input.text !== root.draftText)
            input.text = root.draftText
    }

    control: input
    preferredControlsWidth: fieldWidth + (extra.implicitWidth > 0 ? extra.implicitWidth + 16 : 0)
    onDraftTextChanged: syncText()
    onSecretSetChanged: syncText()
    Component.onCompleted: syncText()

    TextField {
        id: input

        objectName: "settingField"
        width: Math.min(root.fieldWidth, Math.max(80, root.controlsRoom
                                                       - (extra.implicitWidth > 0
                                                          ? extra.implicitWidth + 16 : 0)))
        pal: root.pal
        label: root.label
        mono: true
        shape: "field"
        cornerRadius: 10
        fill: "sunk"
        placeholderText: root.placeholder
        echoMode: root.password ? TextInput.Password : TextInput.Normal
        inputMethodHints: root.digits ? Qt.ImhDigitsOnly : Qt.ImhNone
        validator: root.digits ? digitsOnly : null
        Accessible.description: root.description
        onTextEdited: root.vm.set(root.settingKey, input.text)

        RegularExpressionValidator {
            id: digitsOnly

            regularExpression: /[0-9]*/
        }

        Rectangle {
            objectName: "settingFieldError"
            visible: root.error !== ""
            anchors.fill: parent
            radius: 10
            color: "transparent"
            border.width: 1.5
            border.color: root.pal.red
        }
    }

    Row {
        id: extra

        spacing: 16
        visible: children.length > 0
    }
}
