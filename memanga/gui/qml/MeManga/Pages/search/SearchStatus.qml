// Where the search stands, under the pills: idle, the hint (or why there
// is no search); busy, what is searched and the progress bar 12 px below;
// done, the count of results and the sources answered, the failed count
// in amber, and with no results a hint 10 px below. Each text is read
// out once when it appears, never per streamed result.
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

    function say(text) {
        if (text !== "")
            root.Accessible.announce(text)
    }

    implicitHeight: phase === "busy" ? busy.height + 12 + bar.height
                  : phase === "done" ? done.height : message.height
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

    Label {
        id: message

        objectName: "searchMessage"
        width: root.width
        visible: root.phase === "idle"
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(14)
        wrapMode: Text.WordWrap
        text: root.vm.messageText
    }

    Label {
        id: busy

        objectName: "searchBusyText"
        width: root.width
        visible: root.phase === "busy"
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(14)
        text: root.vm.busyText
    }

    ProgressBar {
        id: bar

        objectName: "searchProgress"
        y: busy.height + 12
        width: root.width
        visible: root.phase === "busy"
        pal: root.pal
        thickness: 5
        value: root.vm.progress
        label: root.vm.progressLabel
    }

    Column {
        id: done

        width: root.width
        visible: root.phase === "done"

        Flow {
            width: parent.width
            spacing: 14

            Row {
                objectName: "searchSummary"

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

            Label {
                objectName: "searchFailed"
                visible: root.vm.failedText !== ""
                pal: root.pal
                tone: "amber"
                font: Theme.sans(13.5, Font.DemiBold)
                text: root.vm.failedText
            }
        }

        Item {
            width: 1
            height: 10
            visible: root.vm.emptyHint !== ""
        }

        Label {
            objectName: "searchEmptyHint"
            width: parent.width
            visible: root.vm.emptyHint !== ""
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(14)
            wrapMode: Text.WordWrap
            text: root.vm.emptyHint
        }
    }
}
