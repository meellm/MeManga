// How the reader shows this series: Scroll, Single or Spread, in three
// equal segments across the card.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    required property DetailViewModel vm

    objectName: "layoutCard"
    fill: "sunk"
    radius: 20
    implicitHeight: layouts.y + layouts.height + 16

    Label {
        id: heading

        objectName: "layoutHeading"
        x: 18
        y: 16
        width: Math.max(0, root.width - 36)
        pal: root.pal
        font: Theme.sans(14, Font.DemiBold)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: qsTr("Reader layout")
    }

    Segmented {
        id: layouts

        objectName: "layoutSegmented"
        x: 18
        y: heading.y + heading.height + 9
        width: heading.width
        pal: root.pal
        label: qsTr("Reader layout")
        compact: true
        pill: true
        fill: true
        track: "sunk2"
        segmentPadH: 6
        segmentPadV: 5
        model: root.vm.layoutChoices
        value: root.vm.layout
        onPicked: v => root.vm.setLayout(v)
    }
}
