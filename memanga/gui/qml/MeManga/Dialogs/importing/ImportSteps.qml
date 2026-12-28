pragma ComponentBehavior: Bound
// The body of the import dialog by step (App.trackerImport.step):
// connecting, reading, the list of series with its filter and lines, one
// row's editor, the confirm step, the import running, its result, and the
// steps that only say something (discard, refused, failed, empty).
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme
import "../tracker"

Loader {
    id: root

    required property Scheme pal
    required property TrackerImportViewModel vm
    property real windowHeight: 750
    readonly property string step: vm ? vm.step : ""
    readonly property var body: item
    readonly property Item firstControl: {
        const body = root.body
        return body ? body.firstControl : null
    }

    objectName: "importStep_" + root.step
    width: parent ? parent.width : 0
    active: root.vm !== null && root.step !== ""
    sourceComponent: {
        switch (root.step) {
        case "connect":
            return connectStep
        case "reading":
            return readingStep
        case "review":
            return reviewStep
        case "edit":
            return editStep
        case "confirm":
            return confirmStep
        case "importing":
            return importingStep
        case "result":
            return resultStep
        default:
            return textStep
        }
    }

    Component {
        id: connectStep

        ImportStepBody {
            pal: root.pal
            firstControl: connectPill

            StepText {
                pal: root.pal
                text: root.vm.connectText
            }

            PillButton {
                id: connectPill

                objectName: "importConnect"
                pal: root.pal
                variant: "primary"
                px: 14
                weight: Font.DemiBold
                vertPadding: 11
                sidePadding: 22
                text: root.vm.connectLabel
                onClicked: root.vm.connectAccount()
            }
        }
    }

    Component {
        id: readingStep

        ImportStepBody {
            pal: root.pal

            StepText {
                pal: root.pal
                text: root.vm.text
            }

            Column {
                width: parent.width
                spacing: 6
                visible: root.vm.readingLines.length > 0

                Repeater {
                    model: root.vm.readingLines

                    Label {
                        required property string modelData

                        width: parent ? parent.width : 0
                        pal: root.pal
                        font: Theme.sans(13.5)
                        wrapMode: Text.Wrap
                        elide: Text.ElideNone
                        text: modelData
                    }
                }
            }

            ProgressBar {
                objectName: "importProgress"
                width: parent.width
                pal: root.pal
                thickness: 6
                indeterminate: true
                label: root.vm.text
            }

            Label {
                width: parent.width
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12.5)
                wrapMode: Text.Wrap
                elide: Text.ElideNone
                text: root.vm.readingHint
            }
        }
    }

    Component {
        id: reviewStep

        ImportStepBody {
            pal: root.pal
            firstControl: list

            ImportFilterRow {
                pal: root.pal
                vm: root.vm
            }

            ImportList {
                id: list

                pal: root.pal
                vm: root.vm
                windowHeight: root.windowHeight
            }

            Column {
                width: parent.width
                spacing: 4
                visible: hidden.text !== "" || totals.text !== "" || truncated.text !== ""

                NoteLine {
                    id: hidden

                    objectName: "importHiddenLine"
                    text: root.vm.hiddenLine
                }

                NoteLine {
                    id: totals

                    objectName: "importTotalsLine"
                    tone: "ink2"
                    text: root.vm.totalsLine
                }

                NoteLine {
                    id: truncated

                    objectName: "importTruncatedLine"
                    text: root.vm.truncatedLine
                }
            }
        }
    }

    Component {
        id: editStep

        ImportEditor {
            pal: root.pal
            editor: root.vm.editor
        }
    }

    Component {
        id: confirmStep

        ImportSummary {
            pal: root.pal
            confirm: root.vm.confirm
        }
    }

    Component {
        id: importingStep

        ImportStepBody {
            pal: root.pal

            StepText {
                pal: root.pal
                text: root.vm.text
            }

            ProgressBar {
                objectName: "importProgress"
                width: parent.width
                pal: root.pal
                thickness: 6
                indeterminate: true
                label: root.vm.text
            }
        }
    }

    Component {
        id: resultStep

        ImportResult {
            pal: root.pal
            result: root.vm.result
        }
    }

    Component {
        id: textStep

        ImportStepBody {
            pal: root.pal

            StepText {
                objectName: "importText"
                pal: root.pal
                text: root.vm.text
            }
        }
    }

    // A line under the list: 12.5 px, ink3 unless told; absent when empty.
    component NoteLine: Label {
        visible: text !== ""
        width: parent ? parent.width : 0
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
    }
}
