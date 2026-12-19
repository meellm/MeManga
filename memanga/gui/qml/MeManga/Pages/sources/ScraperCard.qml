pragma ComponentBehavior: Bound
// The "Scraper updates" card (App.scraperUpdates): the title and the
// status line at the left (amber while updates wait), the buttons at the
// right: "What changed", "Check for updates" and "Update now", each
// present only while it applies, none while busy. Radius 20, padding
// 18 / 22; the buttons go under the text when it would be narrower than
// 280. Every new status is announced. While busy a turning mark sits
// before the status (none without motion).
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    readonly property ScraperUpdatesViewModel su: App.scraperUpdates
    readonly property string statusText: su ? su.statusText : ""
    readonly property bool wraps: 280 + 16 + buttons.width > inner.width
    // A button had the focus and left with it: the next button shown
    // takes it.
    property bool focusWasInButtons: false

    // A hidden button may keep the focus; it counts as gone.
    function anyButtonFocused() {
        return [changes, check, update].some(button => button.visible && button.activeFocus)
    }
    // After a button lost the focus: if it is still shown, the focus went
    // elsewhere on purpose.
    function focusLeft(button) {
        if (button.visible && !anyButtonFocused())
            root.focusWasInButtons = false
    }

    radius: 20
    height: inner.height + 36

    onStatusTextChanged: {
        if (root.visible && statusText !== "")
            root.Accessible.announce(statusText)
    }

    Item {
        id: inner

        x: 22
        y: 18
        width: Math.max(0, root.width - 44)
        height: root.wraps ? text.height + (buttons.width > 0 ? 10 + buttons.height : 0)
                           : Math.max(text.height, buttons.height)

        Column {
            id: text

            y: root.wraps ? 0 : (inner.height - height) / 2
            width: root.wraps || buttons.width === 0 ? inner.width
                                                     : inner.width - buttons.width - 16
            spacing: 3

            Label {
                objectName: "scraperTitle"
                width: parent.width
                pal: root.pal
                font: Theme.sans(14, Font.DemiBold)
                text: qsTr("Scraper updates")
            }

            Item {
                width: parent.width
                height: status.implicitHeight

                Icon {
                    id: mark

                    objectName: "scraperBusy"
                    visible: root.su !== null && root.su.busy && Theme.motion
                    anchors.verticalCenter: parent.verticalCenter
                    name: "retry"
                    pal: root.pal
                    size: 12
                    color: root.pal.ink3

                    RotationAnimation on rotation {
                        running: mark.visible
                        from: 0
                        to: 360
                        duration: 900
                        loops: Animation.Infinite
                    }
                }

                Label {
                    id: status

                    objectName: "scraperStatus"
                    x: mark.visible ? 20 : 0
                    width: parent.width - x
                    pal: root.pal
                    tone: root.su ? root.su.statusTone : "ink2"
                    font: Theme.sans(13)
                    elide: Text.ElideRight
                    text: root.statusText
                    Accessible.role: Accessible.StaticText
                }
            }
        }

        Row {
            id: buttons

            objectName: "scraperButtons"
            x: root.wraps ? 0 : inner.width - width
            y: root.wraps ? text.height + 10 : (inner.height - height) / 2
            spacing: 10

            // A button that leaves with the focus hands it to the next one.
            component CardButton: PillButton {
                pal: root.pal
                fill: "sunk2"
                px: 13.5
                weight: Font.DemiBold
                sidePadding: 18
                vertPadding: 9
                onActiveFocusChanged: {
                    if (activeFocus)
                        root.focusWasInButtons = true
                    else
                        Qt.callLater(root.focusLeft, this)
                }
                onVisibleChanged: {
                    if (visible && root.focusWasInButtons && !root.anyButtonFocused())
                        forceActiveFocus(Qt.TabFocusReason)
                }
            }

            CardButton {
                id: changes

                objectName: "scraperChanges"
                visible: root.su !== null && root.su.canShowChanges && !root.su.busy
                text: qsTr("What changed")
                onClicked: root.su.showChanges()
            }

            CardButton {
                id: check

                objectName: "scraperCheck"
                visible: root.su !== null && root.su.canCheck && !root.su.busy
                text: qsTr("Check for updates")
                onClicked: root.su.check()
            }

            CardButton {
                id: update

                objectName: "scraperUpdate"
                variant: "primary"
                fill: ""
                visible: root.su !== null && root.su.canUpdate && !root.su.busy
                text: qsTr("Update now")
                onClicked: root.su.update()
            }
        }
    }
}
