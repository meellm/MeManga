// The series' progress: the chapters read in large type over the count and
// the percentage, the read bar, then the facts with "Check now". The
// number has CSS line-height 1: the layout counts a 46 px box with the
// number centred in it.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    required property DetailViewModel vm
    readonly property var progress: vm.progress

    objectName: "progressCard"
    radius: Metrics.radiusCardM
    fill: "surface"
    height: 20 + content.height + 20

    Item {
        id: content

        objectName: "progressContent"
        x: 22
        y: 20
        width: Math.max(0, root.width - 44)
        height: facts.y + facts.height

        Label {
            id: number

            objectName: "readNumber"
            y: (46 - height) / 2
            pal: root.pal
            font: Theme.serif(46)
            lineHeightMode: Text.FixedHeight
            lineHeight: 46
            text: String(root.progress.read || 0)
        }

        Label {
            objectName: "readCount"
            x: number.width + 12
            width: Math.max(0, percent.x - 12 - x)
            anchors.baseline: number.baseline
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(15)
            text: root.progress.countText || ""
        }

        Mono {
            id: percent

            objectName: "readPercent"
            x: content.width - width
            anchors.baseline: number.baseline
            visible: text !== ""
            pal: root.pal
            px: 13
            weight: Font.Medium
            text: root.progress.percentText || ""
        }

        ReadBar {
            id: bar

            y: 46 + 14
            width: content.width
            pal: root.pal
            readFraction: root.progress.readFraction || 0
            newFraction: root.progress.newFraction || 0
            label: root.progress.a11y || ""
        }

        FactsGrid {
            id: facts

            y: bar.y + bar.height + 16
            width: content.width
            pal: root.pal
            facts: root.vm.facts
            checkable: true
            checking: root.vm.checking
            onCheckRequested: root.vm.checkNow()
        }
    }
}
