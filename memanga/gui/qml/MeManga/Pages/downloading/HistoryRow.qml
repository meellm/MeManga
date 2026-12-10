// One history row, 62 px high, radius 14 (a failed one tinted red): the
// cover, "Title · Chapter N" over "Saved · PDF · 14 MB" (or "Failed ·
// reason") in the row's tone, the "Sent to Kindle" tag, the time, and an
// 88 px slot at the right with "Read ›", "Retry" or nothing.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property Scheme pal
    required property DownloadHistoryViewModel history
    required property string rowKey
    required property string kind
    required property string title
    required property string chapter
    required property string statusText
    required property string metaText
    required property string tone
    required property bool kindle
    required property string timeText
    required property string dayText
    required property bool canRead
    required property string coverUrl
    required property int hue
    required property int letter
    readonly property bool failed: kind === "failed"

    objectName: "historyRow"
    height: 62
    radius: 14
    color: failed ? pal.redSoft : "transparent"

    Accessible.role: Accessible.ListItem
    Accessible.name: qsTr("%1, chapter %2, %3, %4, %5 %6").arg(title).arg(chapter)
                     .arg(statusText).arg(metaText).arg(dayText).arg(timeText).trim()

    Cover {
        objectName: "historyCover"
        x: 12
        y: (root.height - height) / 2
        width: 30
        height: 44
        radius: 6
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
        id: texts

        objectName: "historyText"
        x: 56
        y: (root.height - height) / 2
        width: Math.max(0, (tag.visible ? tag.x : time.x) - 14 - x)
        height: titleLabel.height + 3 + statusLabel.height

        Label {
            id: titleLabel

            objectName: "historyTitle"
            width: Math.min(implicitWidth, Math.max(0, texts.width - chapterLabel.implicitWidth))
            pal: root.pal
            font: Theme.sans(14, Font.DemiBold)
            text: root.title
            Accessible.ignored: true
        }

        Label {
            id: chapterLabel

            objectName: "historyChapter"
            x: titleLabel.width
            width: Math.min(implicitWidth, texts.width - x)
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(14)
            text: qsTr(" · Chapter %1").arg(root.chapter)
            Accessible.ignored: true
        }

        Label {
            id: statusLabel

            objectName: "historyStatus"
            y: titleLabel.height + 3
            width: Math.min(implicitWidth, texts.width)
            pal: root.pal
            tone: root.tone
            font: Theme.sans(12, Font.DemiBold)
            text: root.statusText
            Accessible.ignored: true
        }

        Label {
            objectName: "historyMeta"
            x: statusLabel.width
            y: statusLabel.y
            width: Math.max(0, texts.width - x)
            pal: root.pal
            tone: root.tone
            font: Theme.sans(12)
            text: root.metaText !== "" ? " · " + root.metaText : ""
            Accessible.ignored: true
        }
    }

    Rectangle {
        id: tag

        objectName: "historyKindle"
        visible: root.kindle
        x: time.x - 14 - width
        y: (root.height - height) / 2
        width: tagText.implicitWidth + 20
        height: tagText.implicitHeight + 6
        radius: height / 2
        color: root.pal.soft("lilac")

        Label {
            id: tagText

            anchors.centerIn: parent
            pal: root.pal
            tone: "lilac"
            font: Theme.sans(11.5, Font.Medium)
            text: qsTr("Sent to Kindle")
            Accessible.ignored: true
        }
    }

    Mono {
        id: time

        objectName: "historyTime"
        x: slot.x - 14 - width
        y: (root.height - height) / 2
        width: 44
        horizontalAlignment: Text.AlignRight
        pal: root.pal
        text: root.timeText
        Accessible.ignored: true
    }

    Item {
        id: slot

        x: root.width - 12 - width
        width: 88
        height: root.height

        T.AbstractButton {
            id: read

            readonly property color ink: root.pal.accent

            objectName: "historyRead"
            visible: root.canRead
            x: slot.width - width
            y: (slot.height - height) / 2
            topPadding: 6
            bottomPadding: 6
            leftPadding: 4
            rightPadding: 4
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus
            implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
            implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
            text: qsTr("Read")

            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Read %1 chapter %2").arg(root.title).arg(root.chapter)

            Keys.onReturnPressed: clicked()
            Keys.onEnterPressed: clicked()
            onClicked: root.history.read(root.rowKey)

            contentItem: Row {
                spacing: 6
                opacity: read.down ? Theme.pressedOpacity : read.hovered ? Theme.hoverOpacity : 1

                Label {
                    anchors.verticalCenter: parent.verticalCenter
                    pal: root.pal
                    color: read.ink
                    font: Theme.sans(13, Font.DemiBold)
                    text: read.text
                    Accessible.ignored: true
                }

                Label {
                    anchors.verticalCenter: parent.verticalCenter
                    pal: root.pal
                    color: read.ink
                    font: Theme.sans(16)
                    text: "›"
                    Accessible.ignored: true
                }
            }

            HoverHandler {
                cursorShape: Qt.PointingHandCursor
            }

            FocusRing {
                pal: root.pal
                active: read.visualFocus
                cornerRadius: 4
            }
        }

        PillButton {
            objectName: "historyRowRetry"
            visible: root.failed
            enabled: root.history !== null && !root.history.retryBusy && !App.shell.offline
            x: slot.width - width
            y: (slot.height - height) / 2
            pal: root.pal
            variant: "dangerSoft"
            fill: "surface"
            glyph: "retry"
            px: 12.5
            sidePadding: 13
            vertPadding: 6
            text: qsTr("Retry")
            toolTip: qsTr("Retry this series' failed chapters")
            Accessible.name: qsTr("Retry the failed chapters of %1").arg(root.title)
            Accessible.description: App.shell.offlineNote
            onClicked: root.history.retryRow(root.rowKey)
        }
    }
}
