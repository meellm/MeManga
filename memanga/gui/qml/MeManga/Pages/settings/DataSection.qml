// "Data" on the Advanced tab (App.settings.data): the library backup, the
// cache of covers and online pages with Clear cache and its size limit,
// the browser components with their installer, and the logs folder.
// While the cache is cleared, "Clearing…" stands in place of its button.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

SettingsSection {
    id: root

    readonly property DataSettings d: App.settings ? App.settings.data : null

    objectName: "settingsData"
    title: qsTr("Data")

    BackupRow {
        objectName: "settingsBackupRow"
        width: parent.width
        pal: root.pal
        d: root.d
    }

    ValueRow {
        objectName: "settingsCacheRow"
        width: parent.width
        pal: root.pal
        label: qsTr("Cover and page cache")
        value: root.d ? root.d.cacheValue : ""
        hint: root.d ? root.d.cacheHint : ""

        RowButton {
            objectName: "settingsClearCache"
            pal: root.pal
            visible: root.d !== null && !root.d.cacheBusy
            text: qsTr("Clear cache")
            onClicked: root.d.clearCache()
        }

        Label {
            objectName: "settingsCacheStatus"
            anchors.verticalCenter: parent ? parent.verticalCenter : undefined
            visible: root.d !== null && root.d.cacheBusy
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(12.5)
            text: qsTr("Clearing…")
        }
    }

    FieldRow {
        objectName: "settingsCacheLimitRow"
        width: parent.width
        pal: root.pal
        settingKey: "cover_cache_max_mb"
        label: qsTr("Cache size limit")
        hint: qsTr("In MB, for the covers.")
        child: true
        digits: true
        fieldWidth: 90
    }

    SettingRow {
        objectName: "settingsBrowserRow"
        width: parent.width
        pal: root.pal
        label: qsTr("Browser components")
        hint: qsTr("Needed for sources that load their pages with a browser.")
              + (root.d && root.d.browserHint !== "" ? " " + root.d.browserHint : "")
        control: installButton

        RowButton {
            id: installButton

            objectName: "settingsInstallBrowsers"
            pal: root.pal
            text: qsTr("Install browser components")
            onClicked: root.d.installBrowsers()
        }
    }

    SettingRow {
        objectName: "settingsLogsRow"
        width: parent.width
        pal: root.pal
        label: qsTr("Logs")
        control: logsButton

        RowButton {
            id: logsButton

            objectName: "settingsOpenLogs"
            pal: root.pal
            text: qsTr("Open logs folder")
            onClicked: root.d.openLogs()
        }
    }
}
