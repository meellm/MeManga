pragma ComponentBehavior: Bound
// "Add manga" (App.addManga): how to add ("Find it for me" is not
// available yet), the series address with what was detected, an optional
// title, a backup source, the chapter reached and the reading status.
// Enter in a single-line field or "Add to library" adds the series when it
// can be added; the view model then closes the dialog. Esc, Cancel and the
// close button close without adding.
// Tab order: the close button, the mode switch, the address, the callout's
// link, the title, the backup toggle, address and delay, the chapter, the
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
    initialFocusItem: linkFields.urlField

    Column {
        objectName: "addBody"
        width: parent ? parent.width : 0
        spacing: 16

        Keys.onReturnPressed: root.submit()
        Keys.onEnterPressed: root.submit()

        Segmented {
            objectName: "addMode"
            width: parent.width
            pal: root.pal
            label: qsTr("How to add")
            fill: true
            segmentPadV: 9
            segmentPadH: 6
            model: [
                { value: "find", label: qsTr("Find it for me"),
                  enabled: root.vm.findAvailable, toolTip: root.vm.findTip },
                { value: "link", label: qsTr("Paste a link") }
            ]
            value: "link"
        }

        LinkFields {
            id: linkFields

            width: parent.width
            pal: root.pal
            vm: root.vm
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
