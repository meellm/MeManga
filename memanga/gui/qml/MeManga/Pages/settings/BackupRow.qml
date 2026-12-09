// "Library backup" in the Data section (App.settings.data): Export,
// Import (merge) and Import (replace) while nothing runs; while an export
// or an import runs, its status in their place (announced) and, while it
// waits for the tracker sync, Cancel. When the buttons return the one
// that started the action takes the focus back.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

SettingRow {
    id: root

    required property DataSettings d
    readonly property bool idle: d === null || d.backupBusy === ""
    readonly property string statusText: d ? d.backupText : ""
    // The button that started the running action, when it had the focus.
    property Item starter: null

    function start(button, action) {
        root.starter = button.activeFocus ? button : null
        action()
    }

    label: qsTr("Library backup")
    hint: qsTr("Export your library with its reading and download history, or import a backup.")
    control: root.idle ? exportButton : cancelButton.visible ? cancelButton : null

    onIdleChanged: {
        if (root.idle && root.starter !== null) {
            const button = root.starter
            root.starter = null
            button.forceActiveFocus(Qt.TabFocusReason)
        }
    }
    onStatusTextChanged: {
        if (root.visible && statusText !== "")
            Accessible.announce(statusText)
    }

    RowButton {
        id: exportButton

        objectName: "settingsExport"
        pal: root.pal
        visible: root.idle
        text: qsTr("Export")
        onClicked: root.start(exportButton, () => root.d.exportBackup())
    }

    RowButton {
        id: mergeButton

        objectName: "settingsImportMerge"
        pal: root.pal
        visible: root.idle
        text: qsTr("Import (merge)")
        onClicked: root.start(mergeButton, () => root.d.importMerge())
    }

    RowButton {
        id: replaceButton

        objectName: "settingsImportReplace"
        pal: root.pal
        visible: root.idle
        text: qsTr("Import (replace)")
        onClicked: root.start(replaceButton, () => root.d.importReplace())
    }

    Label {
        objectName: "settingsBackupStatus"
        anchors.verticalCenter: parent ? parent.verticalCenter : undefined
        visible: !root.idle
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(12.5)
        text: root.statusText
    }

    RowButton {
        id: cancelButton

        objectName: "settingsBackupCancel"
        pal: root.pal
        visible: !root.idle && root.d !== null && root.d.canCancelBackup
        text: qsTr("Cancel")
        onClicked: root.d.cancelBackup()
    }
}
