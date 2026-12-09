// Shows the dialog request on top of the dialog stack. Each request gets
// its own dialog object, created when it reaches the top and answered by
// its serial. Each dialog kind has a RequestLoader here; "Edit series"
// has a HeldLoader, so it stays shown under the "Find a source" dialog.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Dialogs
import MeManga.Theme

Item {
    id: root

    required property Dialogs dialogs
    required property Scheme pal

    // Loads its dialog while a request of `kind` is on top, and recreates
    // it whenever another request of that kind comes on top. A Loader
    // cannot host a popup directly: the sourceComponent is an Item holding
    // the dialog, which copies `serial` once at creation (never binds it).
    component RequestLoader: Loader {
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

    // As RequestLoader, but the dialog stays loaded while its request is
    // anywhere on the stack, under a dialog opened from it.
    component HeldLoader: Loader {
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

    function sync() {
        confirmLoader.sync()
        rangeLoader.sync()
        addLoader.sync()
        editLoader.sync()
        finderLoader.sync()
        removeLoader.sync()
        scrapersLoader.sync()
        errorDetailsLoader.sync()
        browserInstallLoader.sync()
    }

    Component.onCompleted: sync()

    Connections {
        target: root.dialogs

        function onChanged() {
            root.sync()
        }
    }

    RequestLoader {
        id: confirmLoader

        objectName: "confirmLoader"
        dialogs: root.dialogs
        kind: "confirm"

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

    RequestLoader {
        id: rangeLoader

        objectName: "rangeLoader"
        dialogs: root.dialogs
        kind: "downloadRange"

        sourceComponent: Item {
            DownloadRangeDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "downloadRangeDialog"
                pal: root.pal
                visible: true
                range: App.detail.chapters.range

                Component.onCompleted: serial = rangeLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }

    RequestLoader {
        id: addLoader

        objectName: "addLoader"
        dialogs: root.dialogs
        kind: "add"

        sourceComponent: Item {
            AddMangaDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "addDialog"
                pal: root.pal
                visible: true
                vm: App.addManga

                Component.onCompleted: serial = addLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }

    HeldLoader {
        id: editLoader

        objectName: "editLoader"
        dialogs: root.dialogs
        kind: "edit"

        sourceComponent: Item {
            EditSeriesDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "editDialog"
                pal: root.pal
                visible: true

                Component.onCompleted: serial = editLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }

    RequestLoader {
        id: finderLoader

        objectName: "finderLoader"
        dialogs: root.dialogs
        kind: "finder"

        sourceComponent: Item {
            SourceFinderDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "finderDialog"
                pal: root.pal
                visible: true

                Component.onCompleted: serial = finderLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }

    RequestLoader {
        id: removeLoader

        objectName: "removeLoader"
        dialogs: root.dialogs
        kind: "remove"

        sourceComponent: Item {
            RemoveSeriesDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "removeDialog"
                pal: root.pal
                visible: true

                Component.onCompleted: serial = removeLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }

    RequestLoader {
        id: scrapersLoader

        objectName: "scrapersLoader"
        dialogs: root.dialogs
        kind: "scrapers"

        sourceComponent: Item {
            ScraperSummaryDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "scraperSummary"
                pal: root.pal
                visible: true

                Component.onCompleted: serial = scrapersLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }

    RequestLoader {
        id: errorDetailsLoader

        objectName: "errorDetailsLoader"
        dialogs: root.dialogs
        kind: "errorDetails"

        sourceComponent: Item {
            ErrorDetailsDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "errorDetailsDialog"
                pal: root.pal
                visible: true

                Component.onCompleted: serial = errorDetailsLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }

    RequestLoader {
        id: browserInstallLoader

        objectName: "browserInstallLoader"
        dialogs: root.dialogs
        kind: "browserInstall"

        sourceComponent: Item {
            BrowserInstallDialog {
                property int serial: 0 // a copy, never a live binding

                objectName: "browserInstallDialog"
                pal: root.pal
                visible: true

                Component.onCompleted: serial = browserInstallLoader.serial
                onAccepted: root.dialogs.accept(serial)
                onRejected: root.dialogs.reject(serial)
            }
        }
    }
}
