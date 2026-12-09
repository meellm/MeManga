pragma ComponentBehavior: Bound
// "Scraper updates" on the Advanced tab (App.scraperUpdates, the Sources
// card's view-model): the scraper count on its chip, the status under the
// label (amber while updates wait, announced) and the card's buttons,
// each present only while it applies. A button that leaves with the focus
// hands it to the next one present.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

ValueRow {
    id: root

    required property AdvancedSettings a
    readonly property ScraperUpdatesViewModel su: App.scraperUpdates
    readonly property string statusText: su ? su.statusText : ""
    // A button had the focus and left with it: the next one shown takes it.
    property bool focusWasInButtons: false

    function anyButtonFocused() {
        return [changes, check, update].some(button => button.visible && button.activeFocus)
    }
    function focusLeft(button) {
        if (button.visible && !anyButtonFocused())
            root.focusWasInButtons = false
    }

    label: qsTr("Scraper updates")
    value: a ? a.scraperCount : ""
    control: changes.visible ? changes : check.visible ? check : update.visible ? update : null
    hintItems: Label {
        objectName: "settingsScraperStatus"
        width: parent ? parent.width : 0
        visible: text !== ""
        pal: root.pal
        tone: root.su && root.su.statusTone === "amber" ? "amber" : "ink3"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.statusText
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }
    onStatusTextChanged: {
        if (root.visible && statusText !== "")
            Accessible.announce(statusText)
    }

    component ScraperButton: RowButton {
        pal: root.pal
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

    ScraperButton {
        id: changes

        objectName: "settingsScraperChanges"
        visible: root.su !== null && root.su.canShowChanges && !root.su.busy
        text: qsTr("What changed")
        onClicked: root.su.showChanges()
    }

    ScraperButton {
        id: check

        objectName: "settingsScraperCheck"
        visible: root.su !== null && root.su.canCheck && !root.su.busy
        text: qsTr("Check for updates")
        onClicked: root.su.check()
    }

    ScraperButton {
        id: update

        objectName: "settingsScraperUpdate"
        primary: true
        visible: root.su !== null && root.su.canUpdate && !root.su.busy
        text: qsTr("Update now")
        onClicked: root.su.update()
    }
}
