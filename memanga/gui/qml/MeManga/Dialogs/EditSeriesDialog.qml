pragma ComponentBehavior: Bound
// "Edit series" (App.editSeries): the title, the chapter, the primary source and the
// backup card, each address with "Find a source…", which opens the finder
// on top of this dialog. The fields start from the draft and report
// edits; an address the finder found is written into its field here.
// Enter in a single-line field or "Save changes" saves when it can; the
// view model then closes the dialog. Esc, Cancel and the close button
// close without saving.
// Tab order: the close button, the title, the chapter, the primary address,
// its "Find a source…", the backup toggle, address, "Find a source…" and delay,
// Cancel, Save changes.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property EditSeriesViewModel vm: App.editSeries
    // The link that opened the finder: focus goes back to it after.
    property Item finderOpener: null

    // Save the draft. On success the view model answers the request, which
    // closes and removes this dialog: nothing may run here after save().
    function submit() {
        if (root.vm.canSave)
            root.vm.save()
    }

    function find(link, field) {
        root.finderOpener = link
        root.vm.find(field)
    }

    title: qsTr("Edit series")
    panelWidth: 520
    titlePx: 32
    // Enter is handled by the body (submit); the dialog's own Enter rule
    // would answer the request without saving.
    primaryEnabled: false
    initialFocusItem: root.vm.focusField === "backup" ? backupCard.address.input : titleField

    Connections {
        target: root.vm

        function onFieldFilled(field, url) {
            if (field === "primary")
                primaryField.input.text = url
            else
                backupCard.address.input.text = url
        }
    }

    Connections {
        target: App.dialogs

        function onChanged() {
            if (root.finderOpener && App.dialogs.kind === "edit") {
                const link = root.finderOpener
                root.finderOpener = null
                link.forceActiveFocus(Qt.PopupFocusReason)
            }
        }
    }

    Column {
        objectName: "editBody"
        width: parent ? parent.width : 0
        spacing: 16

        Keys.onReturnPressed: root.submit()
        Keys.onEnterPressed: root.submit()

        Column {
            width: parent.width
            spacing: 6

            FieldLabel {
                pal: root.pal
                text: qsTr("Title")
            }

            TextField {
                id: titleField

                objectName: "editTitle"
                width: parent.width
                pal: root.pal
                label: qsTr("Title")
                shape: "field"
                size: "m"
                fill: "surface"
                font: Theme.sans(14)
                Component.onCompleted: text = root.vm.title
                onTextEdited: root.vm.setTitle(text)
            }

            Label {
                objectName: "editTitleProblem"
                width: parent.width
                visible: text !== ""
                pal: root.pal
                tone: "red"
                font: Theme.sans(12.5)
                wrapMode: Text.WordWrap
                text: root.vm.titleProblem
                Accessible.role: Accessible.AlertMessage
            }
        }

        ChapterField {
            width: parent.width
            pal: root.pal
            fieldName: "editChapter"
            startText: root.vm.chapter
            onEdited: text => root.vm.setChapter(text)

            Label {
                objectName: "editChapterNote"
                width: parent.width
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12.5, Font.Medium)
                wrapMode: Text.WordWrap
                text: qsTr("Chapters before this one count as read elsewhere.")
            }
        }

        SourceField {
            id: primaryField

            width: parent.width
            pal: root.pal
            label: qsTr("Primary source")
            fieldName: "editPrimary"
            noteName: "editPrimaryNote"
            linkName: "editPrimaryFind"
            startText: root.vm.primary
            note: root.vm.primaryNote
            tone: root.vm.primaryTone
            onEdited: text => root.vm.setPrimary(text)
            onFindRequested: link => root.find(link, "primary")
        }

        EditBackupCard {
            id: backupCard

            width: parent.width
            pal: root.pal
            vm: root.vm
            onFindRequested: link => root.find(link, "backup")
        }

        Label {
            objectName: "editSaveError"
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
            objectName: "editCancel"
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
            objectName: "editSave"
            pal: root.pal
            variant: "primary"
            px: 14
            weight: Font.DemiBold
            sidePadding: 22
            vertPadding: 11
            enabled: root.vm.canSave
            text: qsTr("Save changes")
            onClicked: root.submit()
        }
    ]
}
