// "Browser components" (App.browserInstall): what is installed, the step,
// the progress (a moving bar while the installer gives no percentage), an
// error, and the installer's output on request. One footer button:
// "Cancel" while the install runs, "Cancelling…" until it stops, then
// "Close". Esc and the close button do what it does: a running install is
// never just closed. The installer's output is plain text.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property BrowserInstallViewModel bi: App.browserInstall

    function act() {
        if (root.bi.phase === "running")
            root.bi.cancel()
        else if (root.bi.phase !== "cancelling")
            root.bi.close_dialog()
    }

    title: qsTr("Browser components")
    panelWidth: 520
    titlePx: 32
    closeOnOutside: false
    ownsClose: true
    primaryEnabled: false
    initialFocusItem: closeButton

    onCloseAsked: root.act()

    Column {
        width: parent ? parent.width : 0
        spacing: 14

        Label {
            objectName: "browserIntro"
            width: parent.width
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(14.5)
            wrapMode: Text.Wrap
            text: qsTr("Firefox and Chromium components for sources that load their pages with a browser, about 250 MB.")
        }

        Label {
            id: step

            objectName: "browserStep"
            width: parent.width
            pal: root.pal
            font: Theme.sans(14, Font.Medium)
            wrapMode: Text.Wrap
            text: root.bi.stepText

            onTextChanged: shown => {
                if (root.opened && shown !== "")
                    step.Accessible.announce(shown)
            }
        }

        ProgressBar {
            objectName: "browserProgress"
            width: parent.width
            pal: root.pal
            thickness: 6
            value: Math.max(0, root.bi.percent) / 100
            indeterminate: root.bi.percent < 0 && root.bi.phase === "running"
            label: qsTr("Install progress")
        }

        Label {
            objectName: "browserError"
            visible: text !== ""
            width: parent.width
            pal: root.pal
            tone: "red"
            font: Theme.sans(13)
            wrapMode: Text.Wrap
            text: root.bi.errorText
        }

        LinkButton {
            objectName: "browserLogToggle"
            pal: root.pal
            text: root.bi.logShown ? qsTr("Hide details") : qsTr("Show details")
            onClicked: root.bi.toggleLog()
        }

        Rectangle {
            id: box

            objectName: "browserLogBox"
            visible: root.bi.logShown
            width: parent.width
            height: 160
            radius: 12
            color: root.pal.sunk

            Flickable {
                id: flick

                // Follows new lines until the user scrolls up.
                property bool follow: true
                property bool byCode: false

                function toEnd() {
                    flick.byCode = true
                    flick.contentY = Math.max(0, flick.contentHeight - flick.height)
                    flick.byCode = false
                }

                objectName: "browserLogFlick"
                anchors.fill: parent
                contentWidth: width
                contentHeight: logText.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                clip: true

                onContentHeightChanged: if (flick.follow) flick.toEnd()
                onHeightChanged: if (flick.follow) flick.toEnd()
                onContentYChanged: {
                    if (!flick.byCode)
                        flick.follow = flick.contentY + flick.height >= flick.contentHeight - 4
                }

                ScrollBar.vertical: ScrollBar {
                    pal: root.pal
                }

                TextEdit {
                    id: logText

                    objectName: "browserLog"
                    width: flick.width
                    padding: 12
                    text: root.bi.log
                    readOnly: true
                    selectByMouse: true
                    selectByKeyboard: true
                    textFormat: TextEdit.PlainText
                    wrapMode: TextEdit.WrapAnywhere
                    font: Theme.mono(12)
                    color: root.pal.ink
                    selectionColor: root.pal.selection
                    selectedTextColor: root.pal.selectionInk
                    activeFocusOnTab: true
                    Accessible.role: Accessible.EditableText
                    Accessible.name: qsTr("Installer output")
                    Accessible.readOnly: true

                    // Tab and Shift+Tab leave the box.
                    Keys.onTabPressed: logText.nextItemInFocusChain(true)
                                              .forceActiveFocus(Qt.TabFocusReason)
                    Keys.onBacktabPressed: logText.nextItemInFocusChain(false)
                                                  .forceActiveFocus(Qt.BacktabFocusReason)
                }
            }

            FocusRing {
                pal: root.pal
                active: logText.activeFocus
                cornerRadius: box.radius
            }
        }
    }

    footer: [
        PillButton {
            id: closeButton

            readonly property bool quiet: root.bi.running

            objectName: "browserClose"
            pal: root.pal
            variant: quiet ? "quiet" : "primary"
            fill: quiet ? "sunk2" : ""
            px: 14
            weight: quiet ? Font.Medium : Font.DemiBold
            sidePadding: quiet ? 20 : 26
            vertPadding: 11
            text: root.bi.closeLabel
            onClicked: root.act()
        }
    ]
}
