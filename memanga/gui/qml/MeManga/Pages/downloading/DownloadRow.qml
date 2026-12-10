// One active download (a row of App.downloads.rows), 80 px high with a
// 1 px line under it: the cover, the title and chapter over the bar and
// the source line, the pages at the right of the title, and a round
// cancel button (a failed row's dismisses it; a cancel on its way shows as
// "Cancelling…" in place of the pages). The bar moves over 500 ms
// once the row has its first value, while motion is on.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property string taskId
    required property string title
    required property string chapter
    required property string status
    required property int index
    required property string pagesText
    required property real progress
    required property string subText
    required property string coverUrl
    required property int hue
    required property int letter
    property Scheme pal: Theme.palette
    required property DownloadsViewModel vm
    property bool last: false
    // Set once the first values are shown: only later changes animate.
    property bool armed: false
    readonly property bool failed: status === "failed"

    objectName: "downloadRow"
    height: 80 + (last ? 0 : 1)

    Accessible.role: Accessible.ListItem
    Accessible.name: qsTr("%1, chapter %2, %3").arg(title).arg(chapter)
                     .arg(failed ? subText : pagesText)

    Component.onCompleted: armed = true

    Cover {
        objectName: "rowCover"
        y: 14
        width: 36
        height: 52
        radius: 7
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
        id: textColumn

        objectName: "rowText"
        x: 52
        y: (80 - height) / 2
        width: Math.max(0, cancelButton.x - 16 - x)
        height: titleLine.height + 9 + bar.height + 6 + subLabel.height

        Item {
            id: titleLine

            width: parent.width
            height: titleLabel.implicitHeight

            Label {
                id: titleLabel

                objectName: "rowTitle"
                width: Math.min(implicitWidth, Math.max(0, pages.x - 12 - chapterLabel.implicitWidth))
                pal: root.pal
                font: Theme.sans(14, Font.DemiBold)
                text: root.title
                Accessible.ignored: true
            }

            Label {
                id: chapterLabel

                objectName: "rowChapter"
                x: titleLabel.width
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(14)
                text: qsTr(" · Chapter %1").arg(root.chapter)
                Accessible.ignored: true
            }

            Mono {
                id: pages

                objectName: "rowPages"
                x: parent.width - width
                y: (parent.height - height) / 2
                pal: root.pal
                tone: root.status === "partial" ? "amber" : "ink3"
                text: root.pagesText
                Accessible.ignored: true
            }
        }

        ProgressBar {
            id: bar

            objectName: "rowBar"
            y: titleLine.height + 9
            width: parent.width
            thickness: 5
            pal: root.pal
            visible: !root.failed
            value: root.progress
            animated: root.armed && Theme.motion
        }

        Label {
            id: subLabel

            objectName: "rowSub"
            y: bar.y + bar.height + 6
            width: parent.width
            pal: root.pal
            tone: root.failed ? "red" : "ink3"
            font: Theme.sans(12)
            text: root.subText
            Accessible.ignored: true
        }
    }

    T.AbstractButton {
        id: cancelButton

        readonly property string name: root.failed ? qsTr("Dismiss")
                                                   : qsTr("Cancel this download")
        readonly property bool lit: hovered || visualFocus

        objectName: "rowCancel"
        x: root.width - width
        y: (80 - height) / 2
        width: 30
        height: 30
        hoverEnabled: true
        focusPolicy: Qt.StrongFocus
        padding: 0

        Accessible.role: Accessible.Button
        Accessible.name: name

        Keys.onReturnPressed: clicked()
        Keys.onEnterPressed: clicked()
        onClicked: root.vm.cancel(root.taskId)

        background: Rectangle {
            objectName: "rowCancelFill"
            radius: 15
            color: cancelButton.lit || cancelButton.down ? root.pal.redSoft : "transparent"
        }

        contentItem: Text {
            objectName: "rowCancelGlyph"
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            font: Theme.sans(12)
            color: cancelButton.lit ? root.pal.red : root.pal.ink3
            text: "✕"
            Accessible.ignored: true
        }

        HoverHandler {
            cursorShape: Qt.PointingHandCursor
        }

        FocusRing {
            pal: root.pal
            active: cancelButton.visualFocus
            cornerRadius: 15
        }

        TooltipLoader {
            owner: cancelButton
            pal: root.pal
            text: cancelButton.name
        }
    }

    Rectangle {
        objectName: "rowLine"
        y: 80
        width: parent.width
        height: 1
        color: root.pal.sunk2
        visible: !root.last
    }
}
