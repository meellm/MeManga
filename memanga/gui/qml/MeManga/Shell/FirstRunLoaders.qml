// The dialog host's loaders for the first run (App.firstRun): "Where
// should downloads go?" and the browser components question. Kept apart
// from DialogHost.qml, which calls sync() with its own loaders.
import QtQuick
import MeManga.Backend
import MeManga.Dialogs
import MeManga.Theme

Item {
    id: root

    required property Dialogs dialogs
    required property Scheme pal

    function sync() {
        folderLoader.sync()
        askLoader.sync()
    }

    RequestLoader {
        id: folderLoader

        objectName: "downloadLocationLoader"
        dialogs: root.dialogs
        kind: "downloadLocation"

        sourceComponent: Item {
            DownloadLocationDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "downloadLocationDialog"
                pal: root.pal
                visible: true

                Component.onCompleted: serial = folderLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }

    RequestLoader {
        id: askLoader

        objectName: "browserAskLoader"
        dialogs: root.dialogs
        kind: "browserAsk"

        sourceComponent: Item {
            BrowserAskDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "browserAskDialog"
                pal: root.pal
                visible: true

                Component.onCompleted: serial = askLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }
}
