pragma ComponentBehavior: Bound
// "Remove series" (App.removeSeries): the question, what removing does
// with the boxes as they are, "Also delete … from this device" (when the
// series has downloaded chapters in its folder) and "Also delete progress
// and history", both off. Cancel has the focus and Enter on it cancels;
// "Remove" needs a click, or Enter or Space while it has the focus. The
// view model closes the dialog after the removal. Titles are plain text.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property RemoveSeriesViewModel vm: App.removeSeries

    title: root.vm.dialogTitle
    panelWidth: 520
    titlePx: 32
    closeOnOutside: false
    primaryEnabled: false
    initialFocusItem: cancelButton

    Column {
        objectName: "removeBody"
        width: parent ? parent.width : 0
        spacing: 16

        Column {
            width: parent.width
            spacing: 8

            Label {
                objectName: "removeQuestion"
                width: parent.width
                pal: root.pal
                tone: "ink2"
                font: Theme.sans(14.5)
                lineHeightMode: Text.FixedHeight
                lineHeight: 22.5
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: root.vm.question
            }

            Label {
                objectName: "removeEffects"
                width: parent.width
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(13)
                lineHeightMode: Text.FixedHeight
                lineHeight: 19
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: root.vm.effects
            }
        }

        Column {
            width: parent.width
            spacing: 8

            OptionBox {
                id: filesBox

                objectName: "removeFilesBox"
                width: parent.width
                visible: root.vm.hasFiles
                pal: root.pal
                text: root.vm.filesLabel
                checked: root.vm.deleteFiles
                onToggled: {
                    root.vm.setDeleteFiles(filesBox.checked)
                    filesBox.checked = Qt.binding(() => root.vm.deleteFiles)
                }
            }

            OptionBox {
                id: purgeBox

                objectName: "removePurgeBox"
                width: parent.width
                pal: root.pal
                text: root.vm.purgeLabel
                checked: root.vm.purge
                onToggled: {
                    root.vm.setPurge(purgeBox.checked)
                    purgeBox.checked = Qt.binding(() => root.vm.purge)
                }
            }
        }

        Label {
            objectName: "removeError"
            width: parent.width
            visible: text !== ""
            pal: root.pal
            tone: "red"
            font: Theme.sans(13)
            wrapMode: Text.WordWrap
            text: root.vm.saveError
            Accessible.role: Accessible.AlertMessage
        }
    }

    footer: [
        PillButton {
            id: cancelButton

            objectName: "removeCancel"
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
            objectName: "removeConfirm"
            pal: root.pal
            variant: "danger"
            px: 14
            weight: Font.DemiBold
            sidePadding: 22
            vertPadding: 11
            text: qsTr("Remove")
            Accessible.description: root.vm.dialogTitle
            onClicked: root.vm.remove()
        }
    ]
}
