pragma ComponentBehavior: Bound
// The history rows (App.downloads.history.rows), newest first: a day
// header 18 px above the first row of each day (the day, then a line to
// the right edge; 6 px to the row), 3 px between the rows of a day. Then
// the empty text, or the "Showing the latest 50 · Show all" line.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property DownloadHistoryViewModel history

    spacing: 0

    Repeater {
        objectName: "historyRows"
        model: root.history ? root.history.rows : null

        Column {
            id: entry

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
            required property bool startsDay
            required property bool canRead
            required property string coverUrl
            required property int hue
            required property int letter

            width: root.width

            Item {
                width: 1
                height: entry.startsDay ? 18 : 3
            }

            Item {
                objectName: "historyDay"
                visible: entry.startsDay
                width: parent.width
                height: dayLabel.height

                Accessible.role: Accessible.Heading
                Accessible.name: entry.dayText

                Label {
                    id: dayLabel

                    objectName: "historyDayText"
                    pal: root.pal
                    tone: "ink3"
                    font: Theme.sans(12, Font.DemiBold)
                    text: entry.dayText
                    Accessible.ignored: true
                }

                Rectangle {
                    objectName: "historyDayLine"
                    x: dayLabel.width + 12
                    y: Math.round((parent.height - height) / 2)
                    width: Math.max(0, parent.width - x)
                    height: 1
                    color: root.pal.line
                }
            }

            Item {
                width: 1
                height: 6
                visible: entry.startsDay
            }

            HistoryRow {
                width: parent.width
                pal: root.pal
                history: root.history
                rowKey: entry.rowKey
                kind: entry.kind
                title: entry.title
                chapter: entry.chapter
                statusText: entry.statusText
                metaText: entry.metaText
                tone: entry.tone
                kindle: entry.kindle
                timeText: entry.timeText
                dayText: entry.dayText
                canRead: entry.canRead
                coverUrl: entry.coverUrl
                hue: entry.hue
                letter: entry.letter
            }
        }
    }

    Label {
        objectName: "historyEmpty"
        visible: root.history !== null && root.history.emptyText !== ""
        width: parent.width
        topPadding: 36
        bottomPadding: 36
        horizontalAlignment: Text.AlignHCenter
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(14)
        text: root.history ? root.history.emptyText : ""
    }

    Item {
        width: 1
        height: 14
        visible: more.visible
    }

    Item {
        id: more

        objectName: "historyMoreLine"
        visible: root.history !== null && root.history.moreText !== ""
        width: parent.width
        height: Math.max(moreText.height, moreLink.height)

        Label {
            id: moreText

            objectName: "historyMoreText"
            x: (parent.width - width - 4 - moreLink.width) / 2
            y: (parent.height - height) / 2
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(13)
            text: root.history ? root.history.moreText : ""
        }

        LinkButton {
            id: moreLink

            objectName: "historyMore"
            x: moreText.x + moreText.width + 4
            y: (parent.height - height) / 2
            pal: root.pal
            text: root.history ? root.history.moreLink : ""
            onClicked: root.history.toggleAll()
        }
    }
}
