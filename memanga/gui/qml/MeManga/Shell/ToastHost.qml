// Shows the toast queue's current toast at the bottom centre of the window
// and announces each new one to assistive technology. Takes no pointer
// input outside the toast itself.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Toasts toasts
    required property Scheme pal

    property int announcedSerial: 0

    z: 1000

    Toast {
        id: toast

        objectName: "toast"
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 28
        maxWidth: Math.min(520, root.width - 32)
        pal: root.pal
        text: root.toasts.text
        kind: root.toasts.kind
        actionLabel: root.toasts.actionLabel
        opacity: root.toasts.visible ? 1 : 0
        visible: opacity > 0

        Behavior on opacity {
            NumberAnimation { duration: Theme.durFast }
        }

        onActionTriggered: root.toasts.triggerAction()
        onHeldChanged: held => root.toasts.setHeld(held)
    }

    Connections {
        target: root.toasts

        function onChanged() {
            if (!root.toasts.visible || root.toasts.serial === root.announcedSerial)
                return
            root.announcedSerial = root.toasts.serial
            toast.Accessible.announce(root.toasts.text,
                                      root.toasts.kind === "error" ? Accessible.Assertive
                                                                   : Accessible.Polite)
        }
    }
}
