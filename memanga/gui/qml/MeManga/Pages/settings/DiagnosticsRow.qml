pragma ComponentBehavior: Bound
// "Diagnostics" on the About tab (App.settings.about): the hint, a "Show
// details" link with, while shown, one line per diagnostics field (the
// label in a 110 px column, the value in Geist Mono, wrapped), and Copy
// diagnostics, as wide as its longest text so the row never moves.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

SettingRow {
    id: root

    required property AboutSettings ab
    readonly property font buttonFont: Theme.sans(12.5, Font.DemiBold)

    label: qsTr("Diagnostics")
    hint: qsTr("Version and environment details for bug reports. The copied text leaves out "
               + "folder paths, user names, e-mail addresses and passwords.")
    control: copyButton

    TextMetrics { id: copyText; font: root.buttonFont; text: qsTr("Copy diagnostics") }
    TextMetrics { id: collectingText; font: root.buttonFont; text: qsTr("Collecting…") }
    TextMetrics { id: copiedText; font: root.buttonFont; text: qsTr("Copied") }
    TextMetrics { id: shownText; font: root.buttonFont; text: copyButton.text }

    hintItems: [
        Item {
            width: 1
            height: 4
        },
        LinkButton {
            objectName: "settingsDiagnosticsToggle"
            pal: root.pal
            px: 12.5
            topPadding: 0
            bottomPadding: 0
            text: root.ab ? root.ab.detailsLabel : ""
            onClicked: root.ab.toggleDetails()
        },
        Item {
            width: 1
            height: 8
            visible: list.visible
        },
        Column {
            id: list

            objectName: "settingsDiagnosticsList"
            width: parent ? parent.width : 0
            spacing: 4
            visible: root.ab !== null && root.ab.detailsShown

            Repeater {
                model: list.visible ? root.ab.rows : []

                Item {
                    id: line

                    required property var modelData

                    objectName: "settingsDiagnosticsLine"
                    width: list.width
                    height: Math.max(name.height, value.height)
                    Accessible.role: Accessible.StaticText
                    Accessible.name: modelData.label + ": " + modelData.value

                    Label {
                        id: name

                        width: 110
                        pal: root.pal
                        tone: "ink3"
                        font: Theme.sans(12.5)
                        text: line.modelData.label
                        Accessible.ignored: true
                    }

                    Label {
                        id: value

                        x: 110
                        width: line.width - 110
                        pal: root.pal
                        tone: "ink"
                        font: Theme.mono(12.5)
                        wrapMode: Text.Wrap
                        elide: Text.ElideNone
                        text: line.modelData.value
                        Accessible.ignored: true
                    }
                }
            }
        }
    ]

    RowButton {
        id: copyButton

        readonly property real widest: Math.max(copyText.advanceWidth,
                                                collectingText.advanceWidth,
                                                copiedText.advanceWidth)

        objectName: "settingsCopyDiagnostics"
        pal: root.pal
        // As wide as the longest label, whatever the shown one measures;
        // the label centred in it.
        implicitWidth: Math.ceil(widest) + 28
        sidePadding: 14 + Math.max(0, Math.ceil(widest) - Math.ceil(shownText.advanceWidth)) / 2
        text: root.ab ? root.ab.copyLabel : qsTr("Copy diagnostics")
        onClicked: root.ab.copy()
    }
}
