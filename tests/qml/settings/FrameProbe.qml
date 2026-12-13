// A window of 1100 x 750 with the settings frame and two test tabs, for
// tests/qml/test_settings_frame.py: "general" with every row kind and a
// dependent row, "reader" with one toggle. Loaded through the snippet
// fixture, so MeManga's modules resolve.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Pages
import MeManga.Theme

Window {
    id: probe

    property alias frame: frame
    property int copies: 0

    width: 1100
    height: 750
    visible: true
    color: Theme.palette.bg

    SettingsFrame {
        id: frame

        objectName: "probeFrame"
        anchors.fill: parent
        pal: Theme.palette
        panels: ({ general: generalPanel, reader: readerPanel })
    }

    Component {
        id: generalPanel

        Column {
            spacing: 26

            SettingsSection {
                objectName: "probeDownloads"
                width: parent.width
                pal: Theme.palette
                title: "Downloads"

                ToggleRow {
                    objectName: "probeAutoRow"
                    width: parent.width
                    pal: Theme.palette
                    settingKey: "auto"
                    label: "Download new chapters"
                }

                ToggleRow {
                    objectName: "probeChildRow"
                    width: parent.width
                    pal: Theme.palette
                    child: true
                    shown: App.settings.values["auto"] === true
                    settingKey: "only_wifi"
                    label: "Only on a fast connection"
                    hint: "Waits for a connection that is not metered."
                }

                FieldRow {
                    objectName: "probeFolderRow"
                    width: parent.width
                    pal: Theme.palette
                    settingKey: "folder"
                    label: "Download folder"
                    hint: "Where chapters are saved."

                    RowButton {
                        objectName: "probeBrowse"
                        pal: Theme.palette
                        text: "Browse"
                    }
                }

                SegmentRow {
                    objectName: "probeFormatRow"
                    width: parent.width
                    pal: Theme.palette
                    settingKey: "format"
                    label: "Format"
                    model: [{ value: "pdf", label: "PDF" }, { value: "epub", label: "EPUB" },
                            { value: "cbz", label: "CBZ" }]
                }

                SliderRow {
                    objectName: "probeWorkersRow"
                    width: parent.width
                    pal: Theme.palette
                    settingKey: "workers"
                    label: "Downloads at once"
                    from: 1
                    to: 8
                }
            }

            SettingsSection {
                objectName: "probeAbout"
                width: parent.width
                pal: Theme.palette
                title: "About"

                ValueRow {
                    objectName: "probeVersionRow"
                    width: parent.width
                    pal: Theme.palette
                    label: "Version"
                    value: "9.9.9"

                    RowButton {
                        objectName: "probeCopy"
                        pal: Theme.palette
                        primary: true
                        text: "Copy"
                        onClicked: probe.copies++
                    }
                }
            }
        }
    }

    Component {
        id: readerPanel

        Column {
            spacing: 26

            SettingsSection {
                width: parent.width
                pal: Theme.palette
                title: "Reading"

                ToggleRow {
                    objectName: "probePrefetchRow"
                    width: parent.width
                    pal: Theme.palette
                    settingKey: "prefetch"
                    label: "Load the next pages early"
                }
            }
        }
    }
}
