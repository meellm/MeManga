pragma ComponentBehavior: Bound
// The Settings page (App.settings): the frame with the panel of each
// tab that is built. The first focus is the rail's current tab.
import QtQuick

SettingsFrame {
    id: root

    objectName: "page_settings"
    panels: ({ general: generalPanel, reader: readerPanel, kindle: kindlePanel,
               trackers: trackersPanel, advanced: advancedPanel, about: aboutPanel })

    Component {
        id: generalPanel

        GeneralPanel {
            pal: root.pal
        }
    }

    Component {
        id: readerPanel

        ReaderPanel {
            pal: root.pal
        }
    }

    Component {
        id: kindlePanel

        KindlePanel {
            pal: root.pal
        }
    }

    Component {
        id: trackersPanel

        TrackersPanel {
            pal: root.pal
        }
    }

    Component {
        id: advancedPanel

        AdvancedPanel {
            pal: root.pal
        }
    }

    Component {
        id: aboutPanel

        AboutPanel {
            pal: root.pal
        }
    }
}
