pragma ComponentBehavior: Bound
// The General tab (App.settings.general): "Appearance" with the theme
// cards (switched at once, outside the draft) and, where MeManga has a
// title bar of its own, "Use the system title bar" (read at the next
// start), "Download format", then
// the "Downloads" card (directory with Browse, concurrent downloads, the
// MangaDex data saver) and the "File naming" card (template with its
// variables, preview). Everything but the theme is saved with the footer.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    readonly property GeneralSettings g: App.settings ? App.settings.general : null

    // Put `text` in the template at its cursor (in place of a selection),
    // the cursor after it, the focus in the field; the draft follows.
    function insertVariable(text) {
        const field = templateRow.field
        const from = field.selectionStart !== field.selectionEnd ? field.selectionStart
                                                                  : field.cursorPosition
        const to = field.selectionStart !== field.selectionEnd ? field.selectionEnd
                                                                : field.cursorPosition
        field.text = field.text.slice(0, from) + text + field.text.slice(to)
        field.cursorPosition = from + text.length
        field.forceActiveFocus(Qt.OtherFocusReason)
        App.settings.set(templateRow.settingKey, field.text)
    }

    objectName: "generalPanel"
    spacing: 26

    Column {
        width: parent.width
        spacing: 12

        Heading {
            objectName: "appearanceTitle"
            width: parent.width
            pal: root.pal
            px: 26
            wrapMode: Text.Wrap
            text: qsTr("Appearance")
            Accessible.name: text
        }

        ThemeCards {
            width: parent.width
            pal: root.pal
        }

        ToggleRow {
            objectName: "settingsTitleBarRow"
            width: parent.width
            pal: root.pal
            shown: root.g !== null && root.g.titleBarRow
            settingKey: "native_title_bar"
            label: qsTr("Use the system title bar")
            hint: qsTr("Takes effect the next time MeManga starts.")
        }
    }

    Column {
        width: parent.width
        spacing: 12

        Heading {
            objectName: "formatTitle"
            width: parent.width
            pal: root.pal
            px: 26
            wrapMode: Text.Wrap
            text: qsTr("Download format")
            Accessible.name: text
        }

        FormatSwitch {
            width: parent.width
            pal: root.pal
            g: root.g
        }
    }

    SettingsSection {
        objectName: "settingsDownloads"
        width: parent.width
        pal: root.pal
        title: qsTr("Downloads")

        FieldRow {
            objectName: "settingsDirectoryRow"
            width: parent.width
            pal: root.pal
            settingKey: "download_dir"
            label: qsTr("Download directory")
            hint: root.g ? root.g.directoryHint : ""
            fieldWidth: 260

            RowButton {
                objectName: "settingsBrowse"
                pal: root.pal
                text: qsTr("Browse")
                onClicked: root.g.browse()
            }
        }

        SliderRow {
            objectName: "settingsConcurrentRow"
            width: parent.width
            pal: root.pal
            settingKey: "max_concurrent"
            label: qsTr("Concurrent downloads")
            hint: root.g ? root.g.concurrentHint : ""
            from: 1
            to: 8
        }

        ToggleRow {
            objectName: "settingsDataSaverRow"
            width: parent.width
            pal: root.pal
            settingKey: "data_saver"
            label: qsTr("MangaDex data saver")
            hint: qsTr("Smaller downloads at lower image quality.")
        }
    }

    SettingsSection {
        objectName: "settingsNaming"
        width: parent.width
        pal: root.pal
        title: qsTr("File naming")

        FieldRow {
            id: templateRow

            objectName: "settingsTemplateRow"
            width: parent.width
            pal: root.pal
            settingKey: "naming_template"
            label: qsTr("Template")
            description: qsTr("Variables: %1").arg(root.g ? root.g.variables.join(" ") : "")
            fieldWidth: 320
            hintItems: Flow {
                objectName: "settingsVariables"
                width: parent ? parent.width : 0
                spacing: 6

                Label {
                    pal: root.pal
                    tone: "ink3"
                    font: Theme.sans(12.5)
                    text: qsTr("Variables:")
                    Accessible.ignored: true
                }

                Repeater {
                    model: root.g ? root.g.variables : []

                    LinkButton {
                        required property string modelData

                        objectName: "settingsVariable"
                        pal: root.pal
                        px: 12.5
                        weight: Font.Normal
                        tone: "ink3"
                        hoverTone: "ink2"
                        topPadding: 0
                        bottomPadding: 0
                        // Tab reaches it; a click keeps the field's
                        // cursor and selection.
                        focusPolicy: Qt.TabFocus
                        text: modelData
                        Accessible.name: qsTr("Insert %1").arg(modelData)
                        onClicked: root.insertVariable(modelData)
                    }
                }
            }
        }

        ValueRow {
            objectName: "settingsPreviewRow"
            width: parent.width
            pal: root.pal
            label: qsTr("Preview")
            value: root.g ? root.g.namingPreview : ""
        }
    }
}
