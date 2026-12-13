// The heading of the grid of every supported source, 34 px under the
// active card and 12 px above the tiles: "All supported" with its
// sub-heading at the left, then the filter field (260 wide) and the
// "Language" pill at the right, bottom-aligned, 12 apart. When the
// heading would be narrower than 200 the field and the pill go under it.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    property Scheme pal: Theme.palette
    required property SourcesViewModel vm
    property alias filterField: field
    readonly property real toolsWidth: field.width + 12 + pill.width
    readonly property bool wraps: 200 + 12 + toolsWidth > width
    readonly property real toolsHeight: Math.max(field.height, pill.height)

    height: 34 + (wraps ? titles.height + 12 + toolsHeight
                        : Math.max(titles.height, toolsHeight)) + 12

    Column {
        id: titles

        y: root.wraps ? 34 : root.height - 12 - height
        width: root.wraps ? root.width : root.width - root.toolsWidth - 12
        spacing: 4

        Heading {
            objectName: "supportedTitle"
            width: parent.width
            pal: root.pal
            px: 28
            text: qsTr("All supported")
        }

        Label {
            objectName: "supportedSub"
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            wrapMode: Text.WordWrap
            text: qsTr("Switch a source on to include it in search.")
        }
    }

    TextField {
        id: field

        objectName: "sourcesFilter"
        x: root.wraps ? 0 : pill.x - 12 - width
        y: root.height - 12 - root.toolsHeight + (root.toolsHeight - height)
        width: Math.min(260, root.width)
        pal: root.pal
        shape: "pill"
        fill: "sunk"
        glyph: "search"
        clearable: true
        topPadding: 9
        bottomPadding: 9
        leftPadding: 16 + 22
        rightPadding: 16 + (clearShown ? 24 : 0)
        label: qsTr("Filter sources")
        placeholderText: qsTr("Filter sources by domain…")
        onTextEdited: root.vm.setQuery(text)
        // Esc and the clear button empty the field: the filter follows at once.
        onTextChanged: {
            if (text === "" && root.vm && root.vm.query !== "")
                root.vm.clearQuery()
        }
        Component.onCompleted: text = root.vm ? root.vm.query : ""
    }

    PillButton {
        id: pill

        objectName: "sourcesLanguage"
        x: root.wraps ? field.width + 12 : root.width - width
        y: root.height - 12 - root.toolsHeight + (root.toolsHeight - height)
        pal: root.pal
        fill: "sunk"
        px: 13
        weight: Font.Medium
        sidePadding: 16
        vertPadding: 9
        trailingGlyph: "chevron-down"
        text: qsTr("Language: %1").arg(root.vm ? root.vm.languageLabel : "")
        onClicked: menu.openFor(pill, pill.visualFocus)
        Keys.onDownPressed: menu.openFor(pill, true)
    }

    LanguageMenu {
        id: menu

        pal: root.pal
        choices: root.vm ? root.vm.languageChoices : []
        current: root.vm ? root.vm.language : "all"
        onChosen: value => root.vm.setLanguage(value)
        onClosed: pill.forceActiveFocus(menu.byKey ? Qt.TabFocusReason : Qt.OtherFocusReason)
    }
}
