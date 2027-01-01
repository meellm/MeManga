pragma ComponentBehavior: Bound
import QtQuick
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property string fieldName
    required property string startText
    signal edited(string text)

    spacing: 6

    FieldLabel {
        pal: root.pal
        text: qsTr("I'm currently on chapter")
        note: qsTr("optional")
    }

    TextField {
        objectName: root.fieldName
        width: root.width
        pal: root.pal
        label: qsTr("I'm currently on chapter")
        shape: "field"
        size: "m"
        fill: "surface"
        font: Theme.mono(13.5)
        placeholderText: qsTr("blank = start fresh")
        inputMethodHints: Qt.ImhFormattedNumbersOnly
        validator: RegularExpressionValidator {
            regularExpression: /^\d{0,5}(\.\d{0,2})?$/
        }
        Component.onCompleted: text = root.startText
        onTextEdited: root.edited(text)
    }
}
