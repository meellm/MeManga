// The Advanced tab (App.settings.advanced): "Scrapers" with the scraper
// updates row, "Checking" (the daily check with its time and the system
// schedule, Check now, the connection check, covers on MangaDex, chapter
// counts in search), "Downloads" (partial chapters, a command after
// each chapter) and "Data" (backup, cache, browser components, logs; the
// cache is measured when the panel is made). A child row shows while its
// switch is on in the draft.
import QtQuick
import MeManga.Backend
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    readonly property AdvancedSettings a: App.settings ? App.settings.advanced : null
    readonly property var values: App.settings ? App.settings.values : ({})

    objectName: "advancedPanel"
    spacing: 26

    SettingsSection {
        objectName: "settingsScrapers"
        width: parent.width
        pal: root.pal
        title: qsTr("Scrapers")

        ScraperRow {
            objectName: "settingsScraperRow"
            width: parent.width
            pal: root.pal
            count: root.a ? root.a.scraperCount : ""
        }
    }

    SettingsSection {
        objectName: "settingsChecking"
        width: parent.width
        pal: root.pal
        title: qsTr("Checking")

        ToggleRow {
            objectName: "settingsDailyRow"
            width: parent.width
            pal: root.pal
            settingKey: "cron_enabled"
            label: qsTr("Enable daily auto-check")
            hint: root.a ? root.a.scheduleHint : ""
        }

        FieldRow {
            objectName: "settingsTimeRow"
            width: parent.width
            pal: root.pal
            settingKey: "cron_time"
            label: qsTr("Time")
            child: true
            fieldWidth: 90
            placeholder: "18:00"
            shown: root.values["cron_enabled"] === true
        }

        ScheduleRow {
            objectName: "settingsScheduleRow"
            width: parent.width
            pal: root.pal
            a: root.a
        }

        SettingRow {
            objectName: "settingsCheckNowRow"
            width: parent.width
            pal: root.pal
            label: qsTr("Check now")
            hint: qsTr("Looks for new chapters on every source in your library.")
            control: checkNow

            RowButton {
                id: checkNow

                objectName: "settingsCheckNow"
                pal: root.pal
                enabled: !App.shell.offline
                text: root.a ? root.a.checkLabel : ""
                Accessible.description: App.shell.offlineNote
                onClicked: root.a.checkNow()
            }
        }

        ToggleRow {
            objectName: "settingsNetworkRow"
            width: parent.width
            pal: root.pal
            settingKey: "network_check"
            label: qsTr("Check the internet connection")
            hint: root.a ? root.a.networkHint : ""
        }

        ToggleRow {
            objectName: "settingsCoversRow"
            width: parent.width
            pal: root.pal
            settingKey: "cover_fallback"
            label: qsTr("Find missing covers on MangaDex")
            hint: qsTr("Searches MangaDex by title for covers a source does not provide or that "
                       + "no longer load. Never used while MangaDex is switched off in Sources.")
        }

        ToggleRow {
            objectName: "settingsCountsRow"
            width: parent.width
            pal: root.pal
            settingKey: "search_counts"
            label: qsTr("Show chapter counts in search results")
            hint: qsTr("Loads each result's chapter list from its source. That is at least one "
                       + "more request per result; switch it off on a slow or metered "
                       + "connection.")
        }
    }

    SettingsSection {
        objectName: "settingsDownloadsAdvanced"
        width: parent.width
        pal: root.pal
        title: qsTr("Downloads")

        ToggleRow {
            objectName: "settingsPartialRow"
            width: parent.width
            pal: root.pal
            settingKey: "partial_enabled"
            label: qsTr("Allow partial chapters")
            hint: qsTr("Keep a chapter when a few pages fail.")
        }

        FieldRow {
            objectName: "settingsThresholdRow"
            width: parent.width
            pal: root.pal
            settingKey: "partial_threshold"
            label: qsTr("Max pages allowed to fail")
            hint: qsTr("Percent of a chapter's pages.")
            child: true
            digits: true
            fieldWidth: 70
            shown: root.values["partial_enabled"] === true
        }

        ToggleRow {
            objectName: "settingsPostRow"
            width: parent.width
            pal: root.pal
            settingKey: "post_enabled"
            label: qsTr("Run a command after each chapter download")
        }

        FieldRow {
            objectName: "settingsCommandRow"
            width: parent.width
            pal: root.pal
            settingKey: "post_command"
            label: qsTr("Command")
            hint: root.a ? root.a.commandHint : ""
            child: true
            fieldWidth: 340
            placeholder: "rclone copy {output_path} remote:manga"
            shown: root.values["post_enabled"] === true
        }

        ToggleRow {
            objectName: "settingsPostFailRow"
            width: parent.width
            pal: root.pal
            settingKey: "post_fail"
            label: qsTr("Mark the download failed if the command exits with an error")
            child: true
            shown: root.values["post_enabled"] === true
        }
    }

    DataSection {
        id: dataSection

        width: parent.width
        pal: root.pal
    }

    Component.onCompleted: if (dataSection.d) dataSection.d.shown()
}
