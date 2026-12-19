// "Browser components" (App.firstRun): asked after the window is up when
// Firefox and Chromium are missing. "Download now" opens the installer;
// after a failed install the question comes back as "Installation
// failed" with "Try again" and the error under "Show details" (plain
// text, at most eight lines high, scrolling). Esc and the close button
// are "Skip for now"; "Quit" closes the window. Enter on a button presses
// it; Enter elsewhere never closes the dialog.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property FirstRunViewModel vm: App.firstRun

    title: root.vm.askTitle
    panelWidth: 540
    closeOnOutside: false
    primaryEnabled: false
    initialFocusItem: primary

    FontMetrics {
        id: metrics

        font: Theme.mono(12)
    }

    Column {
        width: parent ? parent.width : 0
        spacing: 14

        StepText {
            objectName: "browserAskText"
            pal: root.pal
            text: root.vm.askText
        }

        LinkButton {
            objectName: "browserAskDetailsToggle"
            visible: root.vm.askDetails !== ""
            pal: root.pal
            text: root.vm.askDetailsShown ? qsTr("Hide details") : qsTr("Show details")
            onClicked: root.vm.toggleAskDetails()
        }

        Rectangle {
            id: box

            objectName: "browserAskDetails"
            visible: root.vm.askDetails !== "" && root.vm.askDetailsShown
            width: parent.width
            height: Math.min(details.implicitHeight, 8 * metrics.lineSpacing + 20)
            radius: 14
            color: root.pal.sunk

            Flickable {
                id: flick

                objectName: "browserAskDetailsFlick"
                anchors.fill: parent
                contentWidth: width
                contentHeight: details.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                interactive: contentHeight > height
                clip: true

                ScrollBar.vertical: ScrollBar {
                    pal: root.pal
                }

                TextEdit {
                    id: details

                    objectName: "browserAskDetailsText"
                    width: flick.width
                    topPadding: 10
                    bottomPadding: 10
                    leftPadding: 12
                    rightPadding: 12
                    text: root.vm.askDetails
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
                    Accessible.name: qsTr("Installation error")
                    Accessible.readOnly: true

                    // Tab and Shift+Tab leave the box.
                    Keys.onTabPressed: details.nextItemInFocusChain(true)
                                              .forceActiveFocus(Qt.TabFocusReason)
                    Keys.onBacktabPressed: details.nextItemInFocusChain(false)
                                                  .forceActiveFocus(Qt.BacktabFocusReason)
                }
            }

            FocusRing {
                pal: root.pal
                active: details.activeFocus
                cornerRadius: box.radius
            }
        }
    }

    footer: [
        Item {
            objectName: "browserAskFooter"
            width: root.availableWidth
            height: primary.height

            PillButton {
                objectName: "browserAskQuit"
                pal: root.pal
                fill: "sunk2"
                px: 14
                weight: Font.Medium
                sidePadding: 20
                vertPadding: 11
                text: qsTr("Quit")
                onClicked: root.vm.quitApp()
            }

            Row {
                anchors.right: parent.right
                spacing: 10

                PillButton {
                    objectName: "browserAskSkip"
                    pal: root.pal
                    fill: "sunk2"
                    px: 14
                    weight: Font.Medium
                    sidePadding: 20
                    vertPadding: 11
                    text: qsTr("Skip for now")
                    onClicked: root.vm.skipBrowsers()
                }

                PillButton {
                    id: primary

                    objectName: "browserAskPrimary"
                    pal: root.pal
                    variant: "primary"
                    px: 14
                    weight: Font.DemiBold
                    sidePadding: 22
                    vertPadding: 11
                    text: root.vm.askPrimary
                    onClicked: root.vm.installBrowsers()
                }
            }
        }
    ]
}
