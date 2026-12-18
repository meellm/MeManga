pragma ComponentBehavior: Bound
// The reader's View menu (the shared Menu, 264 wide): the options of the
// current layout (Direction, Fit with its keys B, W, H and O, and, for
// spreads, "First page alone"; or the strip's width and page gap), then "Use as default for all series"
// and "Reset this series". Every row is declared; the rows and sections of
// the other layout are hidden with no height. A choice applies at once
// and closes the menu; focus then goes back to the View button when it was
// opened from the keyboard, else to the page.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Menu {
    id: root

    required property ReaderViewModel vm
    // The page's key item (focus after a menu opened with the pointer).
    property Item keyTarget: null
    property Item button: null
    property bool byKey: false
    readonly property bool paged: vm.paged
    readonly property bool spreads: vm.layout === "double"

    // Open below `anchor` (the View button), right edges aligned; from the
    // keyboard the first row is made current.
    function openFrom(anchor, fromKeyboard) {
        button = anchor
        byKey = fromKeyboard
        openAt(anchor, anchor.width - implicitWidth, 40, fromKeyboard ? edgeIndex(1) : -1)
    }

    objectName: "viewMenu"

    onClosed: {
        if (byKey && button)
            KeyFocus.give(button, Qt.TabFocusReason)
        else if (keyTarget)
            keyTarget.forceActiveFocus(Qt.OtherFocusReason)
    }

    MenuSection {
        pal: root.pal
        text: qsTr("Direction")
        visible: root.paged
        height: visible ? implicitHeight : 0
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: root.paged; current: root.vm.direction
        option: "direction"; value: "rtl"; text: qsTr("Right to left")
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: root.paged; current: root.vm.direction
        option: "direction"; value: "ltr"; text: qsTr("Left to right")
    }
    ViewMenuGap { shown: root.paged }

    MenuSection {
        pal: root.pal
        text: qsTr("Fit")
        visible: root.paged
        height: visible ? implicitHeight : 0
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: root.paged; current: root.vm.fit
        option: "fit"; value: "page"; text: qsTr("Page")
        hint: "B"
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: root.paged; current: root.vm.fit
        option: "fit"; value: "width"; text: qsTr("Width")
        hint: "W"
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: root.paged; current: root.vm.fit
        option: "fit"; value: "height"; text: qsTr("Height")
        hint: "H"
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: root.paged; current: root.vm.fit
        option: "fit"; value: "original"; text: qsTr("Original")
        hint: "O"
    }
    ViewMenuGap { shown: root.paged }

    MenuSection {
        pal: root.pal
        text: qsTr("Spreads")
        visible: root.spreads
        height: visible ? implicitHeight : 0
    }
    MenuItem {
        objectName: "view_cover_alone"
        pal: root.pal
        text: qsTr("First page alone")
        withToggle: true
        checked: root.vm.coverAlone
        visible: root.spreads
        // Not from `visible`: that reads false while the menu is closed.
        enabled: root.spreads && root.vm.controlsEnabled
        height: visible ? implicitHeight : 0
        onTriggered: root.vm.setOption("cover_alone", !root.vm.coverAlone)
    }
    ViewMenuGap { shown: root.spreads }

    MenuSection {
        pal: root.pal
        text: qsTr("Strip width")
        visible: !root.paged
        height: visible ? implicitHeight : 0
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: !root.paged; current: root.vm.stripWidth
        option: "strip_width"; value: "narrow"; text: qsTr("Narrow")
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: !root.paged; current: root.vm.stripWidth
        option: "strip_width"; value: "medium"; text: qsTr("Medium")
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: !root.paged; current: root.vm.stripWidth
        option: "strip_width"; value: "wide"; text: qsTr("Wide")
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: !root.paged; current: root.vm.stripWidth
        option: "strip_width"; value: "window"; text: qsTr("Window")
    }
    ViewMenuGap { shown: !root.paged }

    MenuSection {
        pal: root.pal
        text: qsTr("Page gap")
        visible: !root.paged
        height: visible ? implicitHeight : 0
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: !root.paged; current: root.vm.pageGap
        option: "page_gap"; value: "none"; text: qsTr("None")
    }
    ViewMenuChoice {
        pal: root.pal; vm: root.vm; shown: !root.paged; current: root.vm.pageGap
        option: "page_gap"; value: "small"; text: qsTr("Small")
    }
    ViewMenuGap { shown: !root.paged }

    MenuSeparator {
        pal: root.pal
    }
    MenuItem {
        objectName: "view_use_default"
        pal: root.pal
        text: qsTr("Use as default for all series")
        topPadding: 8
        bottomPadding: 8
        enabled: root.vm.controlsEnabled
        onTriggered: root.vm.useAsDefault()
    }
    MenuItem {
        objectName: "view_reset"
        pal: root.pal
        text: qsTr("Reset this series")
        topPadding: 8
        bottomPadding: 8
        enabled: root.vm.canResetSeries && root.vm.controlsEnabled
        onTriggered: root.vm.resetSeries()
    }
}
