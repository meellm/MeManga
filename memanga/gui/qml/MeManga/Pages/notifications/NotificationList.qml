pragma ComponentBehavior: Bound
// The notification rows (App.notifications.rows), newest first, as the
// Downloads history: a day header 18 px above the first row of each day
// (the day, then a line to the right edge; 6 px to the row), 3 px between
// the rows of a day. Then the empty text while nothing is shown.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property NotificationsViewModel vm

    spacing: 0

    Repeater {
        objectName: "notificationRows"
        model: root.vm ? root.vm.rows : null

        Column {
            id: entry

            required property string rowKey
            required property string kind
            required property string titleText
            required property string message
            required property string glyph
            required property string markText
            required property string tone
            required property string timeText
            required property string dayText
            required property bool startsDay
            required property bool unread
            required property bool hasDetails
            required property string a11yName

            width: root.width

            Item {
                width: 1
                height: entry.startsDay ? 18 : 3
            }

            Item {
                objectName: "notificationDay"
                visible: entry.startsDay
                width: parent.width
                height: dayLabel.height

                Accessible.role: Accessible.Heading
                Accessible.name: entry.dayText

                Label {
                    id: dayLabel

                    objectName: "notificationDayText"
                    pal: root.pal
                    tone: "ink3"
                    font: Theme.sans(12, Font.DemiBold)
                    text: entry.dayText
                    Accessible.ignored: true
                }

                Rectangle {
                    objectName: "notificationDayLine"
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

            NotificationRow {
                width: parent.width
                pal: root.pal
                vm: root.vm
                rowKey: entry.rowKey
                kind: entry.kind
                titleText: entry.titleText
                message: entry.message
                glyph: entry.glyph
                markText: entry.markText
                tone: entry.tone
                timeText: entry.timeText
                unread: entry.unread
                hasDetails: entry.hasDetails
                a11yName: entry.a11yName
            }
        }
    }

    Label {
        objectName: "notificationsEmpty"
        visible: root.vm !== null && root.vm.emptyText !== ""
        width: parent.width
        topPadding: 36
        bottomPadding: 36
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(14)
        text: root.vm ? root.vm.emptyText : ""
    }
}
