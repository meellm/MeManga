pragma ComponentBehavior: Bound
// One search result (a row of App.search.model), a 100 px card: the cover,
// then the title (one line, its whole text in a tooltip when elided) over
// the source and the chapter count, and at the right "Add" or, for a
// series already in the library, "In library" (not a button). The card is
// not a Tab stop; its Add button is.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    required property string key
    required property string title
    required property string source
    required property string meta
    required property string coverUrl
    required property int hue
    required property int letter
    required property bool inLibrary
    required property string a11yName
    required property string addName

    objectName: "resultRow"
    radius: 20
    height: 100

    Accessible.role: Accessible.ListItem
    Accessible.name: a11yName

    Cover {
        objectName: "resultCover"
        x: 12
        y: 12
        width: 52
        height: 76
        radius: 9
        shadow: false
        pal: root.pal
        covers: App.covers
        coverKey: {
            App.covers.revision // a cover that arrives changes the key
            return root.coverUrl !== "" ? App.covers.key(root.coverUrl) : ""
        }
        hue: root.hue
        letter: root.letter
    }

    Item {
        objectName: "resultText"
        x: 80
        y: (root.height - height) / 2
        width: Math.max(0, action.x - 16 - x)
        height: titleBox.height + 4 + sourceLabel.height + 6 + metaLabel.height

        T.Control {
            id: titleBox

            width: parent.width
            height: titleLabel.implicitHeight
            hoverEnabled: true
            focusPolicy: Qt.NoFocus

            contentItem: Label {
                id: titleLabel

                objectName: "resultTitle"
                pal: root.pal
                font: Theme.sans(16, Font.DemiBold)
                text: root.title
                Accessible.ignored: true
            }

            TooltipLoader {
                owner: titleBox
                pal: root.pal
                text: titleLabel.truncated ? root.title : ""
            }
        }

        Mono {
            id: sourceLabel

            objectName: "resultSource"
            y: titleBox.height + 4
            width: parent.width
            pal: root.pal
            text: root.source
            Accessible.ignored: true
        }

        // Keeps its line while the count is unknown, so nothing moves
        // when it arrives.
        Label {
            id: metaLabel

            objectName: "resultMeta"
            y: sourceLabel.y + sourceLabel.height + 6
            width: parent.width
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(12.5)
            text: root.meta !== "" ? root.meta : " "
            Accessible.ignored: true
        }
    }

    Loader {
        id: action

        x: root.width - 16 - width
        y: (root.height - height) / 2
        sourceComponent: root.inLibrary ? inLibraryLabel : addButton
    }

    Component {
        id: addButton

        PillButton {
            objectName: "resultAdd"
            pal: root.pal
            variant: "primary"
            px: 13
            sidePadding: 18
            vertPadding: 8
            text: qsTr("Add")
            Accessible.name: root.addName
            onClicked: App.search.add(root.key)
        }
    }

    Component {
        id: inLibraryLabel

        Item {
            objectName: "resultInLibrary"
            implicitWidth: inLibraryText.implicitWidth + 36
            implicitHeight: inLibraryText.implicitHeight + 16

            Label {
                id: inLibraryText

                x: 18
                y: 8
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(13, Font.DemiBold)
                text: qsTr("In library")
                Accessible.ignored: true
            }
        }
    }
}
