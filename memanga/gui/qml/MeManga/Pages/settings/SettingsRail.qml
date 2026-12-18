pragma ComponentBehavior: Bound
// The settings tabs (App.settings.tabs), one under the other, 2 px apart,
// at least 170 wide: pills of 14 px, 9 / 16 padding; the current one on
// sunk in ink, DemiBold; the others ink2 (sunk at 60 % under the pointer).
// Only the current tab is a tab stop; Up / Down move to the previous and
// next tab, Home / End to the first and last; Tab enters the panel.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    readonly property SettingsViewModel vm: App.settings
    readonly property var tabs: vm ? vm.tabs : []
    property real widest: 0
    // The current tab's button (the page's first focus).
    readonly property Item currentButton: {
        const tab = root.vm ? root.vm.tab : ""
        for (let i = 0; i < repeater.count; i++) {
            const button = repeater.itemAt(i)
            if (button && i < root.tabs.length && root.tabs[i].value === tab)
                return button
        }
        return null
    }

    // Select tab `index` and focus it (no wrap).
    function pick(index) {
        const i = Math.max(0, Math.min(repeater.count - 1, index))
        const button = repeater.itemAt(i)
        if (!button)
            return
        root.vm.setTab(root.tabs[i].value)
        button.forceActiveFocus(Qt.TabFocusReason)
    }
    // Focus the current tab (after the panel that had the focus went).
    function focusCurrent() {
        for (let i = 0; i < repeater.count; i++) {
            const button = repeater.itemAt(i)
            if (button && root.tabs[i].value === root.vm.tab) {
                button.forceActiveFocus(Qt.OtherFocusReason)
                return
            }
        }
    }

    objectName: "settingsRail"
    spacing: 2
    width: Math.max(170, widest)

    Accessible.role: Accessible.PageTabList
    Accessible.name: qsTr("Settings sections")

    Repeater {
        id: repeater

        model: root.tabs

        T.AbstractButton {
            id: button

            required property var modelData
            required property int index
            readonly property string value: modelData.value
            readonly property bool selected: root.vm !== null && value === root.vm.tab

            objectName: "settingsTab_" + value
            width: root.width
            topPadding: 9
            bottomPadding: 9
            leftPadding: 16
            rightPadding: 16
            hoverEnabled: true
            focusPolicy: selected || activeFocus ? Qt.StrongFocus : Qt.ClickFocus
            implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
            implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
            text: modelData.label
            onImplicitWidthChanged: root.widest = Math.max(root.widest, implicitWidth)
            Component.onCompleted: root.widest = Math.max(root.widest, implicitWidth)

            Accessible.role: Accessible.PageTab
            Accessible.name: text
            checkable: true
            checked: selected
            onToggled: checked = Qt.binding(() => button.selected)

            Keys.onUpPressed: root.pick(index - 1)
            Keys.onDownPressed: root.pick(index + 1)
            Keys.onPressed: event => {
                if (event.key === Qt.Key_Home) {
                    root.pick(0)
                    event.accepted = true
                } else if (event.key === Qt.Key_End) {
                    root.pick(repeater.count - 1)
                    event.accepted = true
                }
            }
            Keys.onReturnPressed: button.clicked()
            Keys.onEnterPressed: button.clicked()
            onClicked: root.vm.setTab(value)

            background: Rectangle {
                radius: height / 2
                color: button.selected ? root.pal.sunk
                                       : button.hovered ? Qt.rgba(root.pal.sunk.r, root.pal.sunk.g,
                                                                  root.pal.sunk.b, 0.6)
                                                        : "transparent"
            }

            contentItem: Label {
                pal: root.pal
                color: button.selected ? root.pal.ink : root.pal.ink2
                font: Theme.sans(14, button.selected ? Font.DemiBold : Font.Normal)
                text: button.text
                Accessible.ignored: true
            }

            HoverHandler {
                cursorShape: Qt.PointingHandCursor
            }

            FocusRing {
                pal: root.pal
                active: button.visualFocus
                cornerRadius: button.height / 2
            }
        }
    }
}
