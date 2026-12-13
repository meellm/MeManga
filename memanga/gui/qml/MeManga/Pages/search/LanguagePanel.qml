pragma ComponentBehavior: Bound
// The language list under the Language pill: a find field, the languages
// of the searchable sources (vm.languages, filtered here by the field) and
// a footer with Clear. Ticking keeps it open. Down from the field goes to
// the list and Up from its first row back; Tab goes field, list, Clear.
// Esc or a press outside the pill closes it; focus then returns to
// `returnFocusTo` when the panel had it (as the close begins, so a press
// outside can still give it to what it lands on). Popup drops its focus
// just before aboutToHide, so the panel notes having had it while open. A
// press on the pill itself never closes it here, so the pill's own click
// can close it without reopening.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

T.Popup {
    id: root

    required property Scheme pal
    required property SearchViewModel vm
    property real maxWidth: 280
    property Item returnFocusTo: null
    property bool hadFocus: false
    readonly property string needle: find.text.trim().toLowerCase()
    readonly property var shown: vm.languages.filter(
        entry => needle === "" || String(entry.label).toLowerCase().indexOf(needle) >= 0)

    function toggleCurrent() {
        const entry = root.shown[list.currentIndex]
        if (entry)
            root.vm.toggleLanguage(entry.code)
    }

    objectName: "languagePanel"
    popupType: T.Popup.Item
    x: 0
    y: 42
    width: Math.min(280, maxWidth)
    // A template Popup has no size of its own: without this its height,
    // and so its background, would be 0 under the field and the list.
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
    padding: 12
    focus: true
    modal: false
    closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutsideParent

    onAboutToShow: {
        hadFocus = false
        find.text = ""
        list.currentIndex = -1
    }
    onOpened: find.forceActiveFocus(Qt.PopupFocusReason)
    onActiveFocusChanged: {
        if (activeFocus)
            hadFocus = true
    }
    onAboutToHide: {
        if (hadFocus && returnFocusTo)
            returnFocusTo.forceActiveFocus(Qt.PopupFocusReason)
    }

    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.durFast }
    }

    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.durFast }
    }

    background: Item {
        Repeater {
            model: root.pal.shadowLayers("menu")

            Shadow {
                required property var modelData

                width: parent ? parent.width : 0
                height: parent ? parent.height : 0
                radius: 18
                blur: modelData.blur
                spread: modelData.spread
                offsetY: modelData.y
                shadowColor: modelData.color
            }
        }

        Rectangle {
            objectName: "languagePanelFill"
            anchors.fill: parent
            radius: 18
            color: root.pal.surface
        }
    }

    contentItem: Column {
        spacing: 8

        TextField {
            id: find

            objectName: "languageFind"
            width: parent.width
            pal: root.pal
            shape: "field"
            size: "s"
            fill: "sunk"
            topPadding: 9
            bottomPadding: 9
            leftPadding: 12
            rightPadding: 12
            label: qsTr("Find a language")
            placeholderText: qsTr("Find a language…")

            Keys.onDownPressed: {
                if (root.shown.length === 0)
                    return
                list.currentIndex = 0
                list.forceActiveFocus(Qt.TabFocusReason)
            }
        }

        ListView {
            id: list

            objectName: "languageList"
            width: parent.width
            height: Math.min(contentHeight, 232)
            visible: root.shown.length > 0
            model: root.shown.length
            spacing: 1
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            keyNavigationEnabled: true
            activeFocusOnTab: true

            Accessible.role: Accessible.List
            Accessible.name: qsTr("Languages")

            onActiveFocusChanged: {
                if (activeFocus && currentIndex < 0 && count > 0)
                    currentIndex = 0
            }

            Keys.onPressed: event => {
                if (event.key === Qt.Key_Up && list.currentIndex <= 0) {
                    find.forceActiveFocus(Qt.BacktabFocusReason)
                } else if (event.key === Qt.Key_Space || event.key === Qt.Key_Return
                           || event.key === Qt.Key_Enter) {
                    root.toggleCurrent()
                } else {
                    return
                }
                event.accepted = true
            }

            delegate: LanguageRow {
                required property int index
                readonly property var entry: root.shown[index] || ({})

                objectName: "languageRow"
                width: ListView.view ? ListView.view.width : 0
                pal: root.pal
                label: entry.label || ""
                ticked: entry.ticked === true
                current: ListView.isCurrentItem && list.activeFocus
                onClicked: {
                    list.currentIndex = index
                    root.vm.toggleLanguage(entry.code)
                }
            }

            T.ScrollBar.vertical: ScrollBar {
                pal: root.pal
            }
        }

        Label {
            objectName: "languageNoMatch"
            width: parent.width
            visible: root.shown.length === 0
            padding: 8
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            text: qsTr("No language matches.")
        }

        Item {
            objectName: "languageFooter"
            width: parent.width
            height: 4 + Math.max(footerText.implicitHeight, clear.implicitHeight)

            Label {
                id: footerText

                x: 4
                y: 4
                width: Math.max(0, parent.width - 8 - (clear.visible ? clear.width + 8 : 0))
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12.5)
                elide: Text.ElideRight
                text: qsTr("Nothing ticked means all languages.")
            }

            LinkButton {
                id: clear

                objectName: "languageClear"
                x: parent.width - 4 - width
                y: 4
                visible: root.vm.hasLanguages
                pal: root.pal
                px: 12.5
                text: qsTr("Clear")
                Accessible.name: qsTr("Clear the ticked languages")
                onClicked: root.vm.clearLanguages()
            }
        }
    }
}
