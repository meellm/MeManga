// Shows the dialog request on top of the dialog stack. Each request gets
// its own dialog object, created when it reaches the top and answered by
// its serial. Later dialog kinds add a loader here.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Dialogs
import MeManga.Theme

Item {
    id: root

    required property Dialogs dialogs
    required property Scheme pal

    // Recreate the loaded dialog whenever another request is on top.
    function sync() {
        const serial = root.dialogs.kind === "confirm" ? root.dialogs.serial : 0
        if (serial === confirmLoader.serial)
            return
        confirmLoader.serial = 0
        confirmLoader.serial = serial
    }

    Component.onCompleted: sync()

    Connections {
        target: root.dialogs

        function onChanged() {
            root.sync()
        }
    }

    Loader {
        id: confirmLoader

        property int serial: 0 // the request the loaded dialog answers

        objectName: "confirmLoader"
        active: serial !== 0

        // A Loader cannot host a popup directly; it lives in this item.
        sourceComponent: Item {
            ConfirmDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "confirmDialog"
                pal: root.pal
                visible: true
                title: root.dialogs.confirmTitle
                message: root.dialogs.confirmMessage
                confirmLabel: root.dialogs.confirmLabel
                cancelLabel: root.dialogs.cancelLabel
                danger: root.dialogs.confirmDanger
                confirmIsDefault: root.dialogs.confirmIsDefault

                Component.onCompleted: serial = confirmLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }
}
