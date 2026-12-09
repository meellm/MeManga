// Where the search stands, under the pills: idle, the hint (or why there
// is no search) and the recent searches 28 px below it; busy, what is
// searched and the progress bar 12 px below; done, the count of results
// and the sources answered, and with no results a hint 10 px below. Once
// a source failed, "N failed · Failure details" (amber; on its own line
// 10 px under the bar while busy) opens the failure panel 12 px below
// that line. Each text is read out once when it appears, never per
// streamed result.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property SearchViewModel vm
    readonly property string phase: vm.state
    readonly property string doneText: vm.headline + " · " + vm.summaryText
    readonly property bool failed: vm.failedText !== "" && phase !== "idle"
    readonly property bool panelShown: panel.visible

    function say(text) {
        if (text !== "")
            root.Accessible.announce(text)
    }

    implicitHeight: column.height
    height: implicitHeight

    onPhaseChanged: say(phase === "busy" ? vm.busyText
                        : phase === "done" ? doneText : vm.messageText)

    Connections {
        target: root.vm

        // A new reason while idle (offline, back online).
        function onMessageTextChanged() {
            if (root.phase === "idle")
                root.say(root.vm.messageText)
        }
    }

    Column {
        id: column

        width: root.width

        Label {
            objectName: "searchMessage"
            width: parent.width
            visible: root.phase === "idle"
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(14)
            wrapMode: Text.WordWrap
            text: root.vm.messageText
        }

        Item {
            width: 1
            height: 28
            visible: recent.visible
        }

        RecentChips {
            id: recent

            width: parent.width
            visible: root.phase === "idle" && root.vm.recent.length > 0
            pal: root.pal
            vm: root.vm
        }

        Label {
            objectName: "searchBusyText"
            width: parent.width
            visible: root.phase === "busy"
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(14)
            text: root.vm.busyText
        }

        Item {
            width: 1
            height: 12
            visible: root.phase === "busy"
        }

        ProgressBar {
            objectName: "searchProgress"
            width: parent.width
            visible: root.phase === "busy"
            pal: root.pal
            thickness: 5
            value: root.vm.progress
            label: root.vm.progressLabel
        }

        Item {
            width: 1
            height: 10
            visible: root.phase === "busy" && root.failed
        }

        Flow {
            objectName: "searchSummaryLine"
            width: parent.width
            visible: root.phase === "done" || root.failed
            spacing: 14

            Row {
                objectName: "searchSummary"
                visible: root.phase === "done"

                Accessible.role: Accessible.StaticText
                Accessible.name: root.doneText

                Label {
                    objectName: "searchHeadline"
                    pal: root.pal
                    font: Theme.sans(13.5, Font.DemiBold)
                    text: root.vm.headline
                    Accessible.ignored: true
                }

                Label {
                    objectName: "searchAnswered"
                    pal: root.pal
                    tone: "ink2"
                    font: Theme.sans(13.5)
                    text: " · " + root.vm.summaryText
                    Accessible.ignored: true
                }
            }

            LinkButton {
                objectName: "searchFailed"
                visible: root.failed
                pal: root.pal
                tone: "amber"
                px: 13.5
                text: root.vm.failedText
                Accessible.name: qsTr("%1. Show failure details")
                    .arg(root.vm.failedText.split(" · ")[0])
                onClicked: root.vm.toggleFailures()
            }
        }

        Item {
            width: 1
            height: 12
            visible: panel.visible
        }

        FailurePanel {
            id: panel

            width: parent.width
            visible: root.vm.failuresOpen && root.phase !== "idle"
            pal: root.pal
            vm: root.vm
        }

        Item {
            width: 1
            height: 10
            visible: hint.visible
        }

        Label {
            id: hint

            objectName: "searchEmptyHint"
            width: parent.width
            visible: root.phase === "done" && root.vm.emptyHint !== ""
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(14)
            wrapMode: Text.WordWrap
            text: root.vm.emptyHint
        }
    }
}
