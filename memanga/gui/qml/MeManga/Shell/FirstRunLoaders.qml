pragma ComponentBehavior: Bound
// The dialog host's loaders for the start and the end of a run: the
// first run's "Where should downloads go?" and browser components
// question (App.firstRun), and the closing wait (App.closeFlow). Kept
// apart from DialogHost.qml, which calls sync() with its own loaders.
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
        closingLoader.sync()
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

    RequestLoader {
        id: closingLoader

        objectName: "closingWaitLoader"
        dialogs: root.dialogs
        kind: "closingWait"

        sourceComponent: Item {
            ClosingWaitDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "closingWaitDialog"
                pal: root.pal
                visible: true

                Component.onCompleted: serial = closingLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }
}
