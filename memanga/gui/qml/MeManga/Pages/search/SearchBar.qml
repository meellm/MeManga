// The search row: the query field (a pill on the surface, with the card
// shadow) and, 10 px after it, the Search button, both as high as the
// field. Return or Enter in the field and the button search; an emptied
// field returns the page to its hint. Offline the button is disabled and
// says why.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property SearchViewModel vm
    readonly property alias field: field
    readonly property alias button: button

    implicitHeight: field.implicitHeight
    height: implicitHeight

    TextField {
        id: field

        objectName: "searchField"
        width: Math.max(0, root.width - 10 - buttonBox.width)
        height: root.height
        pal: root.pal
        shape: "pill"
        size: "l"
        fill: "surface"
        elevated: true
        label: qsTr("Search manga")
        placeholderText: qsTr("Search for manga across enabled sources…")
        onAccepted: root.vm.search(text)
        onTextEdited: root.vm.edited(text)
    }

    // The box hovers even while the button is disabled, so the reason
    // shows (a disabled control gets no hover).
    T.Control {
        id: buttonBox

        objectName: "searchButtonBox"
        x: root.width - width
        width: button.implicitWidth
        height: root.height
        hoverEnabled: true
        focusPolicy: Qt.NoFocus

        contentItem: PillButton {
            id: button

            objectName: "searchButton"
            pal: root.pal
            variant: "ink"
            size: "l"
            px: 15
            sidePadding: 26
            vertPadding: 15
            text: qsTr("Search")
            enabled: root.vm.canSearch
            onClicked: root.vm.search(field.text)
        }

        TooltipLoader {
            owner: buttonBox
            pal: root.pal
            text: root.vm.searchTip
        }
    }
}
