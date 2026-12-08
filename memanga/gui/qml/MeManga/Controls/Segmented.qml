pragma ComponentBehavior: Bound
// A segmented choice (radio group): one tab stop, entered at the selected
// segment and left by Tab / Backtab from any segment; arrows, Home and End pick a neighbour. The owner binds `value`
// and applies `picked`; the control never changes `value` itself. A
// segment with a `glyph` shows that 14 px icon in place of its label (the
// label stays its accessible name).
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.Control {
    id: root

    required property string label
    property Scheme pal: Theme.palette
    property var model: [] // [{ value, label, glyph (optional) }]
    property string value: ""
    property bool compact: false
    property bool fill: false // segments share the width equally
    property bool pill: false
    property string track: "sunk" // "sunk" or "sunk2"
    property string currentDescription: "" // accessible description of the selected segment
    property real segmentPadH: -1 // a segment's left and right padding; -1 = the size's
    property real segmentPadV: -1 // a segment's top and bottom padding; -1 = the size's

    readonly property font segmentFont: compact ? Theme.sans(12.5, Font.Medium)
                                                : Theme.sans(13.5, Font.Medium)
    readonly property int selectedIndex: indexOf(value)

    signal picked(string value)

    function indexOf(v) {
        for (let i = 0; i < model.length; ++i) {
            if (model[i].value === v)
                return i
        }
        return -1
    }
    // Pick the segment `delta` away from the selected one (no wrap).
    function step(delta) {
        const from = Math.max(0, selectedIndex)
        moveTo(Math.max(0, Math.min(model.length - 1, from + delta)))
    }
    function moveTo(index) {
        if (index >= 0 && index < model.length && index !== selectedIndex)
            root.picked(model[index].value)
    }
    // Tab and Backtab leave the group from any segment: a value outside the
    // model makes the first segment a stop beside the focused one.
    function leave(forward) {
        const edge = repeater.itemAt(forward ? repeater.count - 1 : 0)
        const next = edge ? edge.nextItemInFocusChain(forward) : null
        if (next)
            next.forceActiveFocus(forward ? Qt.TabFocusReason : Qt.BacktabFocusReason)
    }
    function segmentHasFocus() {
        for (let i = 0; i < repeater.count; ++i) {
            const s = repeater.itemAt(i)
            if (s && s.activeFocus)
                return true
        }
        return false
    }

    // The focus ring follows a selection made from the keyboard. The index
    // is computed here: `selectedIndex` may not be updated yet when this
    // handler runs.
    onValueChanged: {
        if (!segmentHasFocus())
            return
        const s = repeater.itemAt(indexOf(value))
        if (s)
            s.forceActiveFocus(Qt.TabFocusReason)
    }

    padding: 3
    focusPolicy: Qt.NoFocus
    implicitWidth: (fill ? 240 : content.implicitWidth) + leftPadding + rightPadding
    implicitHeight: content.implicitHeight + topPadding + bottomPadding
    opacity: enabled ? 1 : Theme.disabledOpacity

    Accessible.role: Accessible.Grouping
    Accessible.name: label

    background: Rectangle {
        objectName: "segTrack"
        radius: root.pill ? height / 2 : 14
        color: root.track === "sunk2" ? root.pal.sunk2 : root.pal.sunk
    }

    contentItem: Item {
        id: content

        implicitWidth: row.implicitWidth
        implicitHeight: row.implicitHeight

        // One line (segment lists are short); with `fill` the segments share
        // the width.
        Row {
            id: row

            readonly property real segmentWidth: root.model.length > 0
                ? (content.width - spacing * (root.model.length - 1)) / root.model.length : 0

            spacing: 2

            Repeater {
                id: repeater

                model: root.model

                T.AbstractButton {
                    id: segment

                    required property var modelData
                    required property int index
                    readonly property bool selected: modelData.value === root.value
                    readonly property string glyph: modelData.glyph || ""

                    objectName: "segment"
                    width: root.fill ? row.segmentWidth : implicitWidth
                    topPadding: root.segmentPadV >= 0 ? root.segmentPadV : root.compact ? 6 : 9
                    bottomPadding: topPadding
                    leftPadding: root.segmentPadH >= 0 ? root.segmentPadH : root.compact ? 12 : 14
                    rightPadding: leftPadding
                    implicitWidth: segmentContent.implicitWidth + leftPadding + rightPadding
                    implicitHeight: segmentContent.implicitHeight + topPadding + bottomPadding
                    hoverEnabled: true
                    // The focused segment stays a tab stop until the focus
                    // has moved: Qt 6.8 refuses (with a warning) to take
                    // activeFocusOnTab from the active focus item.
                    focusPolicy: selected || activeFocus
                                 || (root.selectedIndex < 0 && index === 0)
                                 ? Qt.StrongFocus : Qt.NoFocus
                    text: modelData.label

                    Accessible.role: Accessible.RadioButton
                    Accessible.name: modelData.label
                    Accessible.checkable: true
                    Accessible.checked: selected
                    Accessible.description: selected ? root.currentDescription : ""

                    onClicked: {
                        if (!selected)
                            root.picked(modelData.value)
                    }

                    Keys.onPressed: event => {
                        switch (event.key) {
                        case Qt.Key_Left:
                        case Qt.Key_Up:
                            root.step(-1)
                            break
                        case Qt.Key_Right:
                        case Qt.Key_Down:
                            root.step(1)
                            break
                        case Qt.Key_Home:
                            root.moveTo(0)
                            break
                        case Qt.Key_End:
                            root.moveTo(root.model.length - 1)
                            break
                        case Qt.Key_Return:
                        case Qt.Key_Enter:
                            segment.clicked()
                            break
                        case Qt.Key_Tab:
                            root.leave(true)
                            break
                        case Qt.Key_Backtab:
                            root.leave(false)
                            break
                        default:
                            return
                        }
                        event.accepted = true
                    }

                    background: Rectangle {
                        objectName: "segmentFill"
                        radius: root.pill ? height / 2 : 11
                        color: segment.selected ? root.pal.surface
                             : segment.hovered ? (root.track === "sunk2" ? root.pal.line : root.pal.sunk2)
                             : "transparent"
                    }

                    contentItem: Item {
                        id: segmentContent

                        implicitWidth: segment.glyph !== "" ? 14 : segmentText.implicitWidth
                        implicitHeight: segment.glyph !== "" ? 14 : segmentText.implicitHeight

                        Label {
                            id: segmentText

                            objectName: "segmentText"
                            anchors.fill: parent
                            visible: segment.glyph === ""
                            pal: root.pal
                            text: segment.modelData.label
                            font: root.segmentFont
                            color: segment.selected ? root.pal.ink : root.pal.ink2
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            Accessible.ignored: true
                        }

                        Icon {
                            objectName: "segmentGlyph"
                            anchors.centerIn: parent
                            visible: segment.glyph !== ""
                            pal: root.pal
                            name: segment.glyph
                            size: 14
                            color: segment.selected ? root.pal.ink : root.pal.ink2
                        }
                    }

                    HoverHandler {
                        cursorShape: Qt.PointingHandCursor
                    }

                    FocusRing {
                        pal: root.pal
                        active: segment.visualFocus
                        cornerRadius: root.pill ? segment.height / 2 : 11
                    }
                }
            }
        }
    }
}
