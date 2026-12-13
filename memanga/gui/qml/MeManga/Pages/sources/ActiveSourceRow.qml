// One active source (a row of App.sources.active): the health dot, the
// domain (with "Excluded from search" under it when excluded), how many
// manga use it, the health and when it was checked, and a "more" button.
// Padding 13 / 0, 16 apart, a 1 px line under every row but the last.
// Under 760 px the health and checked texts go to a second line under the
// domain. The dot pulses while a probe runs (not without motion).
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property string domain
    required property string usedText
    required property string dotTone
    required property string healthText
    required property string healthTone
    required property string healthDetail
    required property string checkedText
    required property bool excluded
    required property bool busy
    required property int index
    property Scheme pal: Theme.palette
    property bool last: false
    // The card's column for the checked texts (its widest): the rows'
    // texts line up when one has no checked time.
    property real checkedColumn: 0
    readonly property real checkedWidth: checked.text !== "" ? checked.implicitWidth : 0
    readonly property real checkedSpace: Math.max(checkedColumn, checkedWidth)
    readonly property bool narrow: width < 760
    readonly property real gap: 16
    // The first line's height: the domain column, the used text and the button.
    readonly property real lineHeight: Math.max(domainColumn.height, more.height,
                                                narrow ? used.implicitHeight : statusBox.height)

    signal menuRequested(string domain, bool excluded, Item anchor, bool fromKeyboard)

    function focusMore(reason) {
        more.forceActiveFocus(reason)
    }

    objectName: "sourceRow"
    height: 13 + lineHeight + (narrow ? 6 + statusBox.height : 0) + 13 + (last ? 0 : 1)

    Accessible.role: Accessible.ListItem
    Accessible.name: {
        const parts = [domain, usedText, healthText]
        if (checkedText !== "")
            parts.push(checkedText)
        if (excluded)
            parts.push(qsTr("excluded from search"))
        return parts.join(", ")
    }

    StatusDot {
        id: dot

        objectName: "rowDot"
        y: 13 + (root.lineHeight - height) / 2
        size: 8
        pal: root.pal
        tone: root.dotTone

        SequentialAnimation on opacity {
            running: root.busy && Theme.motion
            loops: Animation.Infinite
            onRunningChanged: if (!running) dot.opacity = 1
            NumberAnimation { to: 0.35; duration: 600; easing.type: Easing.InOutSine }
            NumberAnimation { to: 1; duration: 600; easing.type: Easing.InOutSine }
        }
    }

    Column {
        id: domainColumn

        objectName: "rowDomainColumn"
        x: dot.width + root.gap
        y: 13 + (root.lineHeight - height) / 2
        width: Math.max(0, used.x - root.gap - x)
        spacing: 2

        Label {
            objectName: "rowDomain"
            width: parent.width
            pal: root.pal
            font: Theme.mono(13.5, Font.Medium)
            elide: Text.ElideMiddle
            text: root.domain
        }

        Label {
            objectName: "rowExcluded"
            visible: root.excluded
            width: parent.width
            pal: root.pal
            tone: "amber"
            font: Theme.sans(12)
            elide: Text.ElideRight
            text: qsTr("Excluded from search")
        }
    }

    Label {
        id: used

        objectName: "rowUsed"
        x: (root.narrow ? more.x : statusBox.x) - root.gap - width
        y: 13 + (root.lineHeight - height) / 2
        width: 110
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(13)
        elide: Text.ElideRight
        text: root.usedText
    }

    // The health and checked texts: at the right of the used text, or on
    // a second line under the domain.
    Item {
        id: statusBox

        x: root.narrow ? domainColumn.x : more.x - root.gap - width
        y: root.narrow ? 13 + root.lineHeight + 6 : 13 + (root.lineHeight - height) / 2
        width: health.width + (root.checkedSpace > 0 ? root.gap + root.checkedSpace : 0)
        height: Math.max(health.height, checked.height)

        T.Control {
            id: health

            objectName: "rowHealth"
            width: root.narrow ? Math.min(200, Math.max(0, more.x - root.gap - statusBox.x
                                                        - (root.checkedSpace > 0
                                                           ? root.gap + root.checkedSpace : 0)))
                               : 200
            height: healthLabel.implicitHeight
            hoverEnabled: root.healthDetail !== ""
            padding: 0
            Accessible.ignored: true

            contentItem: Label {
                id: healthLabel

                pal: root.pal
                tone: root.healthTone
                font: Theme.sans(13)
                elide: Text.ElideRight
                text: root.healthText
            }

            TooltipLoader {
                owner: health
                pal: root.pal
                text: root.healthDetail
            }
        }

        Label {
            id: checked

            objectName: "rowChecked"
            x: health.width + root.gap
            y: (statusBox.height - height) / 2
            width: implicitWidth
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12)
            text: root.checkedText
        }
    }

    IconButton {
        id: more

        objectName: "rowMore"
        x: root.width - width
        y: 13 + (root.lineHeight - height) / 2
        shape: "round"
        diameter: 28
        glyph: "more"
        pal: root.pal
        label: qsTr("More actions for %1").arg(root.domain)
        onClicked: root.menuRequested(root.domain, root.excluded, more, more.visualFocus)
        Keys.onDownPressed: root.menuRequested(root.domain, root.excluded, more, true)
    }

    Hairline {
        visible: !root.last
        y: root.height - 1
        width: root.width
        pal: root.pal
        tone: "sunk2"
    }
}
