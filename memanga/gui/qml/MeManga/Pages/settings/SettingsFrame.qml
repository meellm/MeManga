pragma ComponentBehavior: Bound
// The settings page's frame (App.settings), 1040 px wide at most: the
// heading; 26 px below, the tab rail at the left and, 28 px to its right,
// the current tab's panel (`panels[tab]`, a Column of SettingsSection,
// 26 px apart) with the footer under it on tabs that have settings. When
// the page is narrower than rail + 28 + 460 the rail goes above the panel.
// A new tab starts at the top; the focus goes to the rail when it was in
// the panel that went. A refused save scrolls to the field and focuses it.
// While there are unsaved changes and the footer is not fully in view, a
// copy of it is pinned to the page's bottom (same x and width as the
// content, 18 px under it, opaque page colour across the page); the
// footer in the content keeps its place but is out of use until it
// scrolls into view. The keys follow from one to the other.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    readonly property SettingsViewModel vm: App.settings
    property alias scroller: scroller
    property var panels: ({}) // tab value -> Component of its panel
    readonly property string shownTab: vm ? vm.tab : ""
    readonly property Item panel: panelLoader.item as Item
    readonly property Item initialFocusItem: rail.currentButton
    // CSS clamp(40px, 5.6vw, 60px) and line-height 1.
    readonly property real headingPx: Math.max(40, Math.min(60, 0.056 * Window.width))
    property bool panelHadFocus: false
    // The footer's bottom edge in the scroller's content.
    readonly property real footerBottom: scroller.topPad + body.y + content.y + footer.y
                                         + footer.height
    // Unsaved changes and the footer not fully in view.
    readonly property bool wantPinned: vm !== null && vm.hasFooter && vm.dirty
                                       && footerBottom > scroller.contentY + scroller.height + 0.5
    // Follows wantPinned; set by its handler so that the keys move first.
    property bool pinned: false

    function inside(item, ancestor) {
        for (let p = item; p; p = p.parent) {
            if (p === ancestor)
                return true
        }
        return false
    }
    // The row of draft key `key` in the panel; null when there is none.
    function findRow(key, item) {
        const start = item === undefined ? root.panel : item
        if (!start)
            return null
        const children = start.children
        for (let i = 0; i < children.length; i++) {
            const child = children[i]
            if (child.settingKey === key && child.shown !== false)
                return child
            const found = findRow(key, child)
            if (found)
                return found
        }
        return null
    }
    function focusField(key) {
        const row = findRow(key)
        if (!row)
            return
        scroller.ensureVisible(row)
        if (row.control)
            row.control.forceActiveFocus(Qt.OtherFocusReason)
    }

    // The button with the keys hands them to the same button of the
    // footer taking over (no scroll).
    onWantPinnedChanged: {
        const from = root.wantPinned ? footer : pinnedFooter
        const to = root.wantPinned ? pinnedFooter : footer
        const which = from.focusedButton
        root.pinned = root.wantPinned
        if (which !== "")
            to.focusButton(which)
    }
    Component.onCompleted: root.pinned = root.wantPinned

    onShownTabChanged: {
        scroller.scrollToTop()
        if (root.panelHadFocus) {
            root.panelHadFocus = false
            Qt.callLater(rail.focusCurrent)
        }
    }

    Connections {
        target: root.vm

        function onFieldFocusRequested(key) {
            Qt.callLater(root.focusField, key)
        }
    }

    Connections {
        target: root.Window.window

        function onActiveFocusItemChanged() {
            const item = root.Window.window ? root.Window.window.activeFocusItem : null
            if (item)
                root.panelHadFocus = root.panel !== null && root.inside(item, root.panel)
        }
    }

    PageScroller {
        id: scroller

        objectName: "pageScroller"
        anchors.fill: parent
        pal: root.pal
        maxWidth: 1040
        spacing: 0
        bottomInset: root.pinned ? pinnedBar.height : 0

        Item {
            width: 1
            height: 22
        }

        // One line as high as the font size; the glyphs may reach outside.
        Item {
            width: parent ? parent.width : 0
            height: Math.round(root.headingPx)

            Heading {
                objectName: "settingsHeading"
                y: (parent.height - height) / 2
                width: parent.width
                pal: root.pal
                px: root.headingPx
                spacing: -1
                text: qsTr("Settings")
            }
        }

        Item {
            width: 1
            height: 26
        }

        Item {
            id: body

            readonly property bool wide: width >= rail.width + 28 + 460

            objectName: "settingsBody"
            width: parent ? parent.width : 0
            height: wide ? Math.max(rail.height, content.height)
                         : rail.height + 28 + content.height

            SettingsRail {
                id: rail

                pal: root.pal
            }

            Column {
                id: content

                objectName: "settingsContent"
                x: body.wide ? rail.width + 28 : 0
                y: body.wide ? 0 : rail.height + 28
                width: body.wide ? body.width - rail.width - 28 : body.width
                spacing: 26

                Loader {
                    id: panelLoader

                    objectName: "settingsPanel"
                    width: parent.width
                    sourceComponent: root.panels[root.shownTab] || null
                }

                SettingsFooter {
                    id: footer

                    objectName: "settingsFooter"
                    width: parent.width
                    visible: root.vm !== null && root.vm.hasFooter
                    enabled: !root.pinned
                    pal: root.pal
                    Accessible.ignored: root.pinned
                }
            }
        }
    }

    // After the scroller: Tab reaches it after the panel's last control.
    Rectangle {
        id: pinnedBar

        objectName: "settingsPinnedBar"
        y: root.height - height
        width: root.width
        height: pinnedFooter.implicitHeight + 18
        color: root.pal.bg
        enabled: root.pinned
        visible: root.pinned || opacity > 0
        opacity: root.pinned ? 1 : 0

        Behavior on opacity {
            enabled: Theme.motion

            NumberAnimation {
                duration: 120
            }
        }

        // Nothing under the bar takes a click; the wheel scrolls the page.
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            hoverEnabled: true
            onWheel: wheel => scroller.scrollBy(wheel.pixelDelta.y !== 0
                                                ? -wheel.pixelDelta.y
                                                : -wheel.angleDelta.y / 120 * Metrics.wheelStep)
        }

        SettingsFooter {
            id: pinnedFooter

            pinned: true
            x: scroller.x - scroller.contentX + body.parent.x + content.x
            width: content.width
            pal: root.pal
        }
    }
}
