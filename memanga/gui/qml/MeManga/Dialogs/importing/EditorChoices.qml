pragma ComponentBehavior: Bound
// A column of radio rows in the import row's editor ("Add or link",
// "Follow"): the radio mark and the text, 13.5 px. A click, Space or
// Return picks a row; the owner applies `picked` and the view-model's
// `current` flag moves the mark. `choices` are [{ text, value, current }].
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property string name
    property var choices: []

    signal picked(string value)

    width: parent ? parent.width : 0
    spacing: 2

    Accessible.role: Accessible.Grouping
    Accessible.name: root.name

    Repeater {
        model: root.choices

        T.AbstractButton {
            id: choice

            required property var modelData
            required property int index

            objectName: root.objectName + "_" + index
            width: root.width
            implicitHeight: Math.max(label.implicitHeight, 14) + 16
            leftPadding: 10
            rightPadding: 10
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus
            checkable: true
            checked: modelData.current === true
            text: modelData.text

            Accessible.role: Accessible.RadioButton
            Accessible.name: text

            onToggled: checked = Qt.binding(() => choice.modelData.current === true)

            Keys.onReturnPressed: choice.clicked()
            Keys.onEnterPressed: choice.clicked()
            onClicked: root.picked(String(modelData.value))

            background: Rectangle {
                radius: 10
                color: choice.hovered ? root.pal.sunk : "transparent"
            }

            contentItem: Item {
                implicitHeight: label.implicitHeight

                RadioDot {
                    anchors.verticalCenter: parent.verticalCenter
                    pal: root.pal
                    checked: choice.modelData.current === true
                }

                Label {
                    id: label

                    x: 14 + 10
                    width: parent.width - x
                    anchors.verticalCenter: parent.verticalCenter
                    pal: root.pal
                    font: Theme.sans(13.5)
                    wrapMode: Text.Wrap
                    elide: Text.ElideNone
                    text: choice.text
                    Accessible.ignored: true
                }
            }

            FocusRing {
                pal: root.pal
                active: choice.visualFocus
                cornerRadius: 10
            }
        }
    }
}
