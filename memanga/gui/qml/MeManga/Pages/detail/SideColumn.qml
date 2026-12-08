// The series page's left column: the cover (decorative: the title is
// beside it), the read button and the sources card.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property DetailViewModel vm
    readonly property alias readButton: readButton

    spacing: 14

    Cover {
        objectName: "detailCover"
        width: root.width
        height: Math.round(width * 1.5)
        radius: 18
        shadow: true
        pal: root.pal
        covers: App.covers
        coverKey: {
            App.covers.revision // a cover that arrives changes the key
            return App.covers.key(root.vm.coverUrl)
        }
        hue: App.covers.hue(root.vm.title)
        letter: App.covers.letter(root.vm.title)
        name: ""
    }

    PillButton {
        id: readButton

        objectName: "readButton"
        width: root.width
        pal: root.pal
        variant: "primary"
        px: 14.5
        weight: Font.DemiBold
        vertPadding: 12
        // The text is centred in the full-width pill.
        sidePadding: Math.max(12, (width - contentItem.implicitWidth) / 2)
        text: root.vm.readLabel
        onClicked: root.vm.read()
    }

    SourcesCard {
        width: root.width
        pal: root.pal
        sources: root.vm.sources
    }
}
