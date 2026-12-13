// The About tab (App.settings.about): one section, "About MeManga", with
// the version, the diagnostics (Copy diagnostics, the details on
// request), the download folder and the settings file (selectable, with
// Open folder; never in the copied text), the scraper updates row of the
// Advanced tab and the license. Nothing on it is saved: no footer. The
// basics and the shared checks are asked for when the panel is made.
import QtQuick
import MeManga.Backend
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    readonly property AboutSettings ab: App.settings ? App.settings.about : null
    readonly property AdvancedSettings a: App.settings ? App.settings.advanced : null

    objectName: "aboutPanel"
    spacing: 26

    SettingsSection {
        objectName: "settingsAbout"
        width: parent.width
        pal: root.pal
        title: qsTr("About MeManga")

        ValueRow {
            objectName: "settingsVersion"
            width: parent.width
            pal: root.pal
            label: qsTr("Version")
            value: root.ab ? root.ab.versionText : ""
            hint: qsTr("The scrapers come with the app: newer ones arrive with each release. "
                       + "The row below checks whether a newer release exists.")
        }

        DiagnosticsRow {
            objectName: "settingsDiagnostics"
            width: parent.width
            pal: root.pal
            ab: root.ab
        }

        PathRow {
            objectName: "settingsAboutDownloads"
            width: parent.width
            pal: root.pal
            label: qsTr("Downloads")
            hint: qsTr("Change it in Settings → General. Not included in the copied diagnostics.")
            path: root.ab ? root.ab.downloadDir : ""
            onOpen: root.ab.openDownloads()
        }

        PathRow {
            objectName: "settingsAboutConfig"
            width: parent.width
            pal: root.pal
            label: qsTr("Settings file")
            hint: qsTr("Not included in the copied diagnostics.")
            path: root.ab ? root.ab.configPath : ""
            onOpen: root.ab.openConfigFolder()
        }

        ScraperRow {
            objectName: "settingsAboutScrapers"
            width: parent.width
            pal: root.pal
            label: qsTr("Scrapers")
            count: root.a ? root.a.scraperCount : ""
        }

        ValueRow {
            objectName: "settingsLicense"
            width: parent.width
            pal: root.pal
            label: qsTr("License")
            value: root.ab ? root.ab.license : ""
        }
    }

    Connections {
        target: root.ab

        function onAnnounced(text) {
            if (root.visible)
                root.Accessible.announce(text)
        }
    }

    Component.onCompleted: if (root.ab) root.ab.shown()
}
