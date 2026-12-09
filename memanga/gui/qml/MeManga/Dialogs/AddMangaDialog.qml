pragma ComponentBehavior: Bound
// "Add manga" (App.addManga): how to add, then by that mode either the
// series name with what was found and picked ("Find it for me"), or the
// series address with what was detected, an optional title and a backup
// source ("Paste a link"); then the chapter reached and the reading status.
// Enter in a single-line field or "Add to library" adds the series when it
// can be added; the view model then closes the dialog. Esc, Cancel and the
// close button close without adding.
// Tab order: the close button, the mode switch, then by mode the name, the
// matches or the pick card's links; or the address, the callout's link,
// the title, the backup toggle, address and delay; then the chapter, the
// status, Cancel, Add to library.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    required property AddMangaViewModel vm

    // Add the series. On success the view model answers the request, which
    // closes and removes this dialog: nothing may run here after add().
    function submit() {
        if (root.vm.canAdd)
            root.vm.add()
    }

    title: qsTr("Add manga")
    panelWidth: 540
    // Enter is handled by the body (submit); the dialog's own Enter rule
    // stays off.
    primaryEnabled: false
    initialFocusItem: fields.firstField

    Column {
        objectName: "addBody"
        width: parent ? parent.width : 0
        spacing: 16

        Keys.onReturnPressed: root.submit()
        Keys.onEnterPressed: root.submit()

        Segmented {
            id: modeSwitch

            objectName: "addMode"
            width: parent.width
            pal: root.pal
            label: qsTr("How to add")
            fill: true
            segmentPadV: 9
            segmentPadH: 6
            model: [
                { value: "name", label: qsTr("Find it for me") },
                { value: "link", label: qsTr("Paste a link") }
            ]
            value: root.vm.mode
            onPicked: value => root.vm.setMode(value)
        }

        // The fields of the mode, made anew on each switch, so they start
        // from the draft as it is (a pick sent to "Paste a link" included).
        Loader {
            id: fields

            // The field a switch or the opening focuses.
            property Item firstField: null

            objectName: "addFields"
            // Its width goes to the fields; their height comes back.
            width: parent.width
            sourceComponent: root.vm.mode === "name" ? nameFields : linkFields
            // A switch from inside the fields ("paste a link", "Choose the
            // sources myself") moves the focus on; the mode switch keeps it.
            onLoaded: {
                if (root.opened && !modeSwitch.segmentHasFocus() && fields.firstField)
                    fields.firstField.forceActiveFocus(Qt.TabFocusReason)
            }
        }

        ProgressFields {
            width: parent.width
            pal: root.pal
            vm: root.vm
        }

        Label {
            objectName: "addSaveError"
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

    Component {
        id: nameFields

        NameFields {
            id: nameBody

            pal: root.pal
            vm: root.vm
            Component.onCompleted: fields.firstField = nameBody.nameField
        }
    }

    Component {
        id: linkFields

        LinkFields {
            id: linkBody

            pal: root.pal
            vm: root.vm
            Component.onCompleted: fields.firstField = linkBody.urlField
        }
    }

    footer: [
        PillButton {
            objectName: "addCancel"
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
            objectName: "addConfirm"
            pal: root.pal
            variant: "primary"
            px: 14
            weight: Font.DemiBold
            sidePadding: 22
            vertPadding: 11
            enabled: root.vm.canAdd
            text: qsTr("Add to library")
            onClicked: root.submit()
        }
    ]
}
