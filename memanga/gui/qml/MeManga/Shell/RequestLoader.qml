// The dialog host's loader for one dialog kind: it loads its dialog
// while a request of `kind` is on top, and recreates it whenever another
// request of that kind comes on top. A Loader cannot host a popup
// directly: the sourceComponent is an Item holding the dialog, which
// copies `serial` once at creation (never binds it).
import QtQuick
import MeManga.Backend

Loader {
    id: loader

    required property Dialogs dialogs
    required property string kind
    property int serial: 0 // the request the loaded dialog answers

    function sync() {
        const top = loader.dialogs.kind === loader.kind ? loader.dialogs.serial : 0
        if (top === loader.serial)
            return
        loader.serial = 0
        loader.serial = top
    }

    active: serial !== 0
}
