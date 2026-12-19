// The Reader tab (App.settings.reader): "Defaults", the layout and the
// reading options every series without its own uses (the keys "Use as
// default" in the reader writes), and "Behaviour": the reader background,
// reading online, the click zones, prefetching and removing a chapter
// after reading it. Everything is saved with the footer.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    readonly property ReaderSettings r: App.settings ? App.settings.reader : null

    objectName: "readerPanel"
    spacing: 26

    SettingsSection {
        objectName: "settingsDefaults"
        width: parent.width
        pal: root.pal
        title: qsTr("Defaults")

        SegmentRow {
            objectName: "settingsLayoutRow"
            width: parent.width
            pal: root.pal
            settingKey: "reader_mode"
            label: qsTr("Layout")
            hint: qsTr("Used by every series that has no layout of its own. Change one series "
                       + "from View options in the reader.")
            model: root.r ? root.r.modeChoices : []
        }

        SegmentRow {
            objectName: "settingsDirectionRow"
            width: parent.width
            pal: root.pal
            settingKey: "reader_direction"
            label: qsTr("Reading direction")
            hint: qsTr("Single page and spreads. Also mirrors the page slider.")
            model: root.r ? root.r.directionChoices : []
        }

        SegmentRow {
            objectName: "settingsFitRow"
            width: parent.width
            pal: root.pal
            settingKey: "reader_fit"
            label: qsTr("Fit")
            hint: qsTr("Single page and spreads.")
            model: root.r ? root.r.fitChoices : []
        }

        ToggleRow {
            objectName: "settingsCoverRow"
            width: parent.width
            pal: root.pal
            settingKey: "reader_cover_alone"
            label: qsTr("First page alone in spreads")
            hint: qsTr("Keeps the cover on its own so later pages pair up correctly.")
        }

        SegmentRow {
            objectName: "settingsStripRow"
            width: parent.width
            pal: root.pal
            settingKey: "reader_strip_width"
            label: qsTr("Strip width")
            hint: qsTr("Continuous scroll.")
            model: root.r ? root.r.stripChoices : []
        }

        SegmentRow {
            objectName: "settingsGapRow"
            width: parent.width
            pal: root.pal
            settingKey: "reader_page_gap"
            label: qsTr("Page gap")
            hint: qsTr("Continuous scroll.")
            model: root.r ? root.r.gapChoices : []
        }
    }

    SettingsSection {
        objectName: "settingsBehaviour"
        width: parent.width
        pal: root.pal
        title: qsTr("Behaviour")

        SegmentRow {
            objectName: "settingsBackgroundRow"
            width: parent.width
            pal: root.pal
            settingKey: "reader_background"
            label: qsTr("Reader background")
            hint: qsTr("Follow theme matches the rest of the app. Always dark keeps the reader "
                       + "dark in the light theme.")
            model: root.r ? root.r.backgroundChoices : []
        }

        ToggleRow {
            objectName: "settingsOnlineRow"
            width: parent.width
            pal: root.pal
            settingKey: "read_online"
            label: qsTr("Read online without downloading")
            hint: qsTr("Pages load from the source as you read, like a website. Chapters you "
                       + "have downloaded still open from this device.")
        }

        ToggleRow {
            objectName: "settingsZonesRow"
            width: parent.width
            pal: root.pal
            settingKey: "click_zones"
            label: qsTr("Click the page edges to turn pages")
            hint: qsTr("The left and right thirds of the page. Follows the reading direction.")
        }

        ToggleRow {
            objectName: "settingsPrefetchRow"
            width: parent.width
            pal: root.pal
            settingKey: "prefetch_next"
            label: qsTr("Prefetch the next chapter while reading")
        }

        ToggleRow {
            objectName: "settingsRemoveRow"
            width: parent.width
            pal: root.pal
            settingKey: "remove_after_read"
            label: qsTr("Remove a chapter from this device after reading it")
            hint: root.r ? root.r.removeHint : ""
        }
    }
}
