pragma ComponentBehavior: Bound
// The page tabs of the title bar: one tab stop, entered at the selected
// tab and left by Tab / Backtab from any tab; Left / Right move the focus,
// Space / Return / Enter open the focused tab. The owner applies `picked`; the bar never navigates.
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    property string current: "" // the highlighted page; "" for none
    property string downloadsBadge: "" // empty = no badge
    property bool settingsDot: false // unsaved settings: an amber dot after "Settings"

    readonly property var tabs: [
        { page: "library", label: qsTr("Library") },
        { page: "search", label: qsTr("Search") },
        { page: "downloads", label: qsTr("Downloads") },
        { page: "sources", label: qsTr("Sources") },
        { page: "settings", label: qsTr("Settings") }
    ]

    signal picked(string page)

    // Focus the tab `delta` away from `index` (no wrap, no page change).
    function moveFocus(index, delta) {
        const tab = repeater.itemAt(Math.max(0, Math.min(repeater.count - 1, index + delta)))
        if (tab)
            tab.forceActiveFocus(Qt.TabFocusReason)
    }
    // Tab and Backtab leave the bar from any tab. After a shortcut picks
    // another page the focused tab and the selected one are both stops
    // until the focus moves (see focusPolicy); Qt's own chain would stop
    // on the second.
    function leave(forward) {
        const edge = repeater.itemAt(forward ? repeater.count - 1 : 0)
        const next = edge ? edge.nextItemInFocusChain(forward) : null
        if (next)
            next.forceActiveFocus(forward ? Qt.TabFocusReason : Qt.BacktabFocusReason)
    }

    implicitHeight: Metrics.titleBarHeight
    implicitWidth: row.implicitWidth

    Accessible.role: Accessible.PageTabList
    Accessible.name: qsTr("Pages")

    Row {
        id: row

        height: parent.height
        spacing: Metrics.tabGap

        Repeater {
            id: repeater

            model: root.tabs

            T.AbstractButton {
                id: tab

                required property var modelData
                required property int index
                readonly property bool selected: modelData.page === root.current
                readonly property string page: modelData.page

                objectName: "tab"
                height: row.height
                padding: 0
                hoverEnabled: true
                // The focused tab stays a tab stop until the focus moves:
                // Qt 6.8 refuses (with a warning) to take activeFocusOnTab
                // from the active focus item (a shortcut changing the page).
                focusPolicy: selected || activeFocus || (root.current === "" && index === 0)
                             ? Qt.StrongFocus : Qt.ClickFocus
                implicitWidth: content.implicitWidth
                implicitHeight: content.implicitHeight

                Accessible.role: Accessible.PageTab
                Accessible.name: page === "downloads" && root.downloadsBadge !== ""
                                 ? qsTr("Downloads, %1 in progress").arg(root.downloadsBadge)
                                 : page === "settings" && root.settingsDot
                                   ? qsTr("Settings, unsaved changes")
                                   : modelData.label
                checkable: true
                checked: selected
                onToggled: checked = Qt.binding(() => tab.selected)

                Keys.onLeftPressed: root.moveFocus(index, -1)
                Keys.onRightPressed: root.moveFocus(index, 1)
                Keys.onReturnPressed: tab.clicked()
                Keys.onEnterPressed: tab.clicked()
                Keys.onTabPressed: event => {
                    // Tab with Shift (from some virtual keyboards) leaves
                    // backward, as Backtab does.
                    root.leave(!(event.modifiers & Qt.ShiftModifier))
                    event.accepted = true
                }
                Keys.onBacktabPressed: event => {
                    root.leave(false)
                    event.accepted = true
                }

                onClicked: root.picked(page)

                contentItem: Item {
                    id: content

                    implicitWidth: labelRow.implicitWidth
                    implicitHeight: labelRow.implicitHeight

                    Row {
                        id: labelRow

                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 7

                        Label {
                            id: tabLabel

                            objectName: "tabLabel"
                            anchors.verticalCenter: parent.verticalCenter
                            text: tab.modelData.label
                            pal: root.pal
                            font: Theme.tab
                            color: tab.selected || tab.hovered || tab.visualFocus
                                   ? root.pal.ink : root.pal.ink2
                            elide: Text.ElideNone
                            Accessible.ignored: true
                        }

                        Badge {
                            anchors.verticalCenter: parent.verticalCenter
                            pal: root.pal
                            text: tab.page === "downloads" ? root.downloadsBadge : ""
                        }
                    }

                    // In the gap after the label: the tab keeps its width.
                    Rectangle {
                        objectName: "tabDot"
                        visible: tab.page === "settings" && root.settingsDot
                        x: labelRow.x + tabLabel.width + 6
                        y: Math.round((parent.height - height) / 2)
                        width: 6
                        height: 6
                        radius: 3
                        color: root.pal.amber
                    }
                }

                Rectangle {
                    objectName: "tabLine"
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: Metrics.tabLineHeight
                    color: root.pal.ink
                    visible: tab.selected
                }

                HoverHandler {
                    cursorShape: Qt.PointingHandCursor
                }

                // Hugs the label, not the full bar height.
                FocusRing {
                    pal: root.pal
                    active: tab.visualFocus
                    cornerRadius: 6
                    anchors.topMargin: 10
                    anchors.bottomMargin: 10
                }
            }
        }
    }
}
