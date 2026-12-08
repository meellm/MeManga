pragma ComponentBehavior: Bound
// "Download chapters" from the series page: From and To chapter fields,
// three quick picks, "Skip chapters already on this device", and a note
// saying how many chapters will be queued. Enter in a field or Download
// queues them and closes; Esc, Cancel and the close button close.
// Tab order: From, To, the quick picks, the check box, Cancel, Download,
// the close button.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    required property DownloadRangeViewModel range

    // A labelled chapter number field.
    component RangeField: Column {
        id: field

        required property Scheme pal
        required property string label
        required property string value
        required property string note
        readonly property alias input: input

        signal edited(string text)

        spacing: 6

        Label {
            pal: field.pal
            font: Theme.sans(13, Font.DemiBold)
            text: field.label
            Accessible.ignored: true
        }

        TextField {
            id: input

            objectName: field.objectName + "Input"
            width: field.width
            pal: field.pal
            label: field.label
            shape: "field"
            size: "m"
            fill: "surface"
            font: Theme.mono(14)
            text: field.value
            inputMethodHints: Qt.ImhFormattedNumbersOnly
            validator: RegularExpressionValidator {
                regularExpression: /^[0-9]{0,5}([.][0-9]{0,2})?$/
            }
            Accessible.description: field.note
            onTextEdited: field.edited(text)
        }
    }

    // Queue the previewed chapters, then close.
    function submit() {
        if (root.range.canAccept && root.range.accept())
            root.accept()
    }

    title: qsTr("Download chapters")
    panelWidth: 540
    // Enter is handled by the body (submit), so the request is always made
    // before the dialog closes; the dialog's own Enter rule stays off.
    primaryEnabled: false
    initialFocusItem: fromField.input

    onOpened: fromField.input.selectAll()

    Column {
        objectName: "rangeBody"
        width: parent ? parent.width : 0
        spacing: 14

        Keys.onReturnPressed: root.submit()
        Keys.onEnterPressed: root.submit()

        Row {
            id: fields

            width: parent.width
            spacing: 14

            RangeField {
                id: fromField

                objectName: "fromField"
                width: (fields.width - fields.spacing) / 2
                pal: root.pal
                label: qsTr("From chapter")
                value: root.range.fromText
                note: root.range.note
                onEdited: text => root.range.setFrom(text)
            }

            RangeField {
                objectName: "toField"
                width: (fields.width - fields.spacing) / 2
                pal: root.pal
                label: qsTr("To chapter")
                value: root.range.toText
                note: root.range.note
                onEdited: text => root.range.setTo(text)
            }
        }

        Flow {
            objectName: "quickPicks"
            width: parent.width
            spacing: 8
            visible: root.range.quick.length > 0

            Repeater {
                model: root.range.quick

                delegate: PillButton {
                    required property var modelData

                    objectName: "quick_" + modelData.key
                    pal: root.pal
                    fill: "sunk"
                    hoverFill: "sunk2"
                    px: 12.5
                    weight: Font.Medium
                    sidePadding: 13
                    vertPadding: 6
                    text: modelData.label
                    onClicked: root.range.pick(modelData.key)
                }
            }
        }

        CheckBox {
            id: skip

            objectName: "skipExisting"
            pal: root.pal
            text: qsTr("Skip chapters already on this device")
            checked: root.range.skip
            onToggled: {
                root.range.setSkip(skip.checked)
                skip.checked = Qt.binding(() => root.range.skip)
            }
        }

        Rectangle {
            id: noteBox

            readonly property bool accent: root.range.noteTone === "accent"

            objectName: "rangeNote"
            width: parent.width
            height: noteText.implicitHeight + 22
            radius: 14
            color: accent ? root.pal.accentSoft : root.pal.sunk
            Accessible.role: Accessible.StaticText
            Accessible.name: root.range.note

            Label {
                id: noteText

                objectName: "rangeNoteText"
                x: 14
                y: 11
                width: parent.width - 28
                pal: root.pal
                tone: noteBox.accent ? "accent" : "ink2"
                font: Theme.sans(13, Font.Medium)
                wrapMode: Text.WordWrap
                text: root.range.note
                Accessible.ignored: true
            }
        }
    }

    footer: [
        PillButton {
            objectName: "rangeCancel"
            pal: root.pal
            fill: "sunk2"
            px: 14
            weight: Font.Medium
            sidePadding: 20
            vertPadding: 11
            text: qsTr("Cancel")
            onClicked: root.close()
        },
        PillButton {
            objectName: "rangeAccept"
            pal: root.pal
            variant: "primary"
            px: 14
            weight: Font.DemiBold
            sidePadding: 22
            vertPadding: 11
            enabled: root.range.canAccept
            text: root.range.buttonText
            onClicked: root.submit()
        }
    ]
}
