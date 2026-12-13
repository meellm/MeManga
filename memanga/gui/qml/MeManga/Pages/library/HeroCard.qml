// The hero card above the shelf: the series to resume (or the one added
// last) with its cover, title, reading line, progress and two buttons.
// The text column comes first in the tab order: Resume, Chapters, then the
// cover.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Card {
    id: root

    property var hero: ({}) // LibraryViewModel.hero
    // The window's width, for the fluid cover and title sizes.
    property real windowWidth: Window.width > 0 ? Window.width : Metrics.windowWidth
    readonly property alias primaryButton: primary
    readonly property int pad: 26
    readonly property int coverWidth: Metrics.clamp(110, Math.round(0.16 * windowWidth), 176)
    readonly property int coverHeight: Math.round(coverWidth * 1.5)
    // The text column's height without its flexible space (at least 20).
    readonly property real textHeight: meta.y + meta.height + 20 + bar.height + 18 + buttons.height

    signal resumeClicked()
    signal openClicked(string key)

    fill: "surface"
    radius: 24
    implicitHeight: pad + Math.max(coverHeight, textHeight) + pad

    Item {
        id: textColumn

        objectName: "heroText"
        x: root.pad + root.coverWidth + root.pad
        y: root.pad
        width: Math.max(0, root.width - x - root.pad)
        height: Math.max(0, root.height - 2 * root.pad)

        Label {
            id: eyebrow

            objectName: "heroEyebrow"
            width: parent.width
            pal: root.pal
            tone: "accent"
            font: Theme.sans(12, Font.DemiBold)
            text: root.hero.eyebrow || ""
        }

        Heading {
            id: title

            objectName: "heroTitle"
            y: eyebrow.height + 10
            width: parent.width
            pal: root.pal
            px: Metrics.clamp(34, Math.round(0.044 * root.windowWidth), 52)
            spacing: -1
            lineHeightMode: Text.ProportionalHeight
            lineHeight: 1.0
            wrapMode: Text.Wrap
            maximumLineCount: 3
            text: root.hero.title || ""

            TapHandler {
                onTapped: root.openClicked(root.hero.key || "")
            }
            HoverHandler {
                cursorShape: Qt.PointingHandCursor
            }
        }

        Label {
            id: line

            objectName: "heroLine"
            y: title.y + title.height + 12
            width: parent.width
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(14)
            text: root.hero.line || ""
        }

        Mono {
            id: meta

            objectName: "heroMeta"
            y: line.y + line.height + 6
            width: parent.width
            pal: root.pal
            text: root.hero.meta || ""
        }

        ProgressBar {
            id: bar

            objectName: "heroProgress"
            y: Math.max(meta.y + meta.height + 20, parent.height - buttons.height - 18 - height)
            width: parent.width
            pal: root.pal
            thickness: 5
            tone: "accent"
            track: "sunk2"
            value: root.hero.progress || 0
            label: qsTr("Reading progress")
        }

        Flow {
            id: buttons

            objectName: "heroButtons"
            y: bar.y + bar.height + 18
            width: parent.width
            spacing: 10

            PillButton {
                id: primary

                objectName: "heroResume"
                pal: root.pal
                variant: "primary"
                size: "l"
                text: root.hero.button || ""
                onClicked: root.resumeClicked()
            }

            PillButton {
                objectName: "heroChapters"
                pal: root.pal
                variant: "quiet"
                fill: "sunk2"
                size: "l"
                sidePadding: 18
                weight: Font.Medium
                text: qsTr("Chapters")
                onClicked: root.openClicked(root.hero.key || "")
            }
        }
    }

    T.AbstractButton {
        id: coverButton

        objectName: "heroCoverButton"
        x: root.pad
        y: root.pad
        width: root.coverWidth
        height: root.coverHeight
        padding: 0
        hoverEnabled: true
        focusPolicy: Qt.StrongFocus

        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Open %1").arg(root.hero.title || "")

        onClicked: root.openClicked(root.hero.key || "")
        Keys.onReturnPressed: coverButton.clicked()
        Keys.onEnterPressed: coverButton.clicked()

        contentItem: Cover {
            objectName: "heroCover"
            pal: root.pal
            radius: 14
            shadow: true
            covers: App.covers
            coverKey: {
                App.covers.revision // a cover that arrives changes the key
                return App.covers.key(root.hero.coverUrl || "")
            }
            hue: App.covers.hue(root.hero.title || "")
            letter: App.covers.letter(root.hero.title || "")
        }

        HoverHandler {
            cursorShape: Qt.PointingHandCursor
        }

        FocusRing {
            pal: root.pal
            active: coverButton.visualFocus
            cornerRadius: 14
        }
    }
}
