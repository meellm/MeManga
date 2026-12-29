// A small whole-number field. Shows `value` unless being edited; what is typed
// is clamped to from..to and reported by `edited` when it differs.
// Up / Down report value ± 1. The owner applies `edited`; the field never
// changes `value` itself.
import QtQuick
import MeManga.Theme

TextField {
    id: root

    property int from: 0
    property int to: 99
    property int value: 0
    property int lastShown: 0

    signal edited(int value)

    function show() {
        root.text = String(root.value)
        root.lastShown = root.value
    }
    function report() {
        const parsed = parseInt(root.text, 10)
        const number = isNaN(parsed) ? root.lastShown
                                     : Math.max(root.from, Math.min(root.to, parsed))
        if (number !== root.value)
            root.edited(number)
    }

    shape: "field"
    mono: true
    implicitWidth: 72
    horizontalAlignment: TextInput.AlignHCenter
    inputMethodHints: Qt.ImhDigitsOnly
    // Digits only, any value: an IntValidator would refuse "250" with
    // `to: 99` instead of letting the commit clamp it.
    validator: RegularExpressionValidator {
        regularExpression: root.from < 0 ? /-?[0-9]{0,6}/ : /[0-9]{0,6}/
    }

    Component.onCompleted: show()
    onValueChanged: {
        if (!root.activeFocus)
            show()
    }
    onTextEdited: report()
    onEditingFinished: {
        report()
        show()
    }
    onActiveFocusChanged: {
        if (!root.activeFocus)
            show()
    }

    // The text follows what the owner did with the step.
    Keys.onUpPressed: {
        if (root.value < root.to)
            root.edited(root.value + 1)
        show()
    }
    Keys.onDownPressed: {
        if (root.value > root.from)
            root.edited(root.value - 1)
        show()
    }
}
