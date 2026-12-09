// As RequestLoader, but the dialog stays loaded while its request is
// anywhere on the stack, under a dialog opened from it ("Edit series"
// under "Find a source").
import QtQuick
import MeManga.Backend

Loader {
    id: held

    required property Dialogs dialogs
    required property string kind
    property int serial: 0

    function sync() {
        if (held.dialogs.kind === held.kind && held.dialogs.serial !== held.serial) {
            held.serial = 0
            held.serial = held.dialogs.serial
        } else if (held.serial !== 0 && !held.dialogs.holds(held.serial)) {
            held.serial = 0
        }
    }

    active: serial !== 0
}
