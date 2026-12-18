pragma ComponentBehavior: Bound
// A segmented choice (radio group): one tab stop, entered at the selected
// segment and left by Tab / Backtab from any segment; arrows, Home and End pick a neighbour. The owner binds `value`
// and applies `picked`; the control never changes `value` itself. A
// segment with a `glyph` shows that 14 px icon in place of its label (the
// label stays its accessible name). A segment with `enabled: false` cannot
// be picked yet: dimmed, never a tab stop, skipped by the keys, and its
// `toolTip` shows on hover. With `wrap` the segments go on more lines
// when the control is narrower than they are (`naturalWidth`).
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.Control {
    id: root

    required property string label
    property Scheme pal: Theme.palette
    property var model: [] // [{ value, label, glyph, enabled, toolTip (optional) }]
    property string value: ""
    property bool compact: false
    property bool fill: false // segments share the width (see fillWidths)
    property bool pill: false
    property string track: "sunk" // "sunk", "sunk2" or "surface"
    property string currentDescription: "" // accessible description of the selected segment
    property real segmentPadH: -1 // a segment's left and right padding; -1 = the size's
    property real segmentPadV: -1 // a segment's top and bottom padding; -1 = the size's
    property real trackPadding: 3 // between the track and the segments
    property bool wrap: false
    // The segments' width on one line (not the wrapped width).
    readonly property real naturalWidth: {
        let w = 0
        for (let i = 0; i < repeater.count; ++i) {
            const s = repeater.itemAt(i)
            if (s)
                w += s.implicitWidth
        }
        return w + row.spacing * Math.max(0, repeater.count - 1)
    }

    // With `fill`: each segment's width. They share the width equally, but
    // none is narrower than its label (as flex items keep their content
    // width): the others share the rest. Too narrow for every label, equal
    // shares again.
    readonly property var fillWidths: {
        const n = repeater.count
        const natural = []
        for (let i = 0; i < n; ++i)
            natural.push(repeater.itemAt(i) ? repeater.itemAt(i).implicitWidth : 0)
        const total = content.width - row.spacing * Math.max(0, n - 1)
        if (natural.reduce((sum, w) => sum + w, 0) > total)
            return natural.map(() => total / Math.max(1, n))
        const open = natural.map(() => true)
        for (let pass = 0; pass < n; ++pass) {
            const fixed = natural.reduce((sum, w, i) => sum + (open[i] ? 0 : w), 0)
            const share = (total - fixed) / Math.max(1, open.filter(o => o).length)
            const wide = natural.findIndex((w, i) => open[i] && w > share)
            if (wide < 0)
                return natural.map((w, i) => open[i] ? share : w)
            open[wide] = false
        }
        return natural
    }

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
    function available(index) {
        return index >= 0 && index < model.length && model[index].enabled !== false
    }
    // The first (`delta` 1) or last (`delta` -1) segment that can be picked.
    function edge(delta) {
        let i = delta > 0 ? 0 : model.length - 1
        while (i >= 0 && i < model.length && !available(i))
            i += delta
        return i
    }
    // Pick the next segment that can be picked `delta` away from the
    // selected one (no wrap).
    function step(delta) {
        let i = Math.max(0, selectedIndex) + delta
        while (i >= 0 && i < model.length && !available(i))
            i += delta
        moveTo(i)
    }
    function moveTo(index) {
        if (available(index) && index !== selectedIndex)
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

    padding: trackPadding
    focusPolicy: Qt.NoFocus
    implicitWidth: (fill ? 240 : naturalWidth) + leftPadding + rightPadding
    implicitHeight: content.implicitHeight + topPadding + bottomPadding
    opacity: enabled ? 1 : Theme.disabledOpacity

    Accessible.role: Accessible.Grouping
    Accessible.name: label

    background: Rectangle {
        objectName: "segTrack"
        radius: root.pill ? height / 2 : 14
        color: root.track === "sunk2" ? root.pal.sunk2
             : root.track === "surface" ? root.pal.surface : root.pal.sunk
    }

    contentItem: Item {
        id: content

        implicitWidth: root.naturalWidth
        implicitHeight: row.implicitHeight

        // One line unless `wrap` (segment lists are short); with `fill` the
        // segments share the width.
        Flow {
            id: row

            // A set width makes the Flow wrap; unset, it keeps one line
            // (also at the natural width, against rounding).
            width: root.wrap && !root.fill && content.width < root.naturalWidth - 0.5
                   ? content.width : undefined
            spacing: 2

            Repeater {
                id: repeater

                model: root.model

                T.AbstractButton {
                    id: segment

                    required property var modelData
                    required property int index
                    readonly property bool selected: modelData.value === root.value
                    readonly property bool available: modelData.enabled !== false
                    readonly property string glyph: modelData.glyph || ""

                    objectName: "segment"
                    width: root.fill ? (root.fillWidths[index] ?? implicitWidth) : implicitWidth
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
                    focusPolicy: available && (selected || activeFocus
                                 || (root.selectedIndex < 0 && index === root.edge(1)))
                                 ? Qt.StrongFocus : Qt.NoFocus
                    opacity: available ? 1 : 0.45
                    text: modelData.label

                    Accessible.role: Accessible.RadioButton
                    Accessible.name: modelData.label
                    Accessible.checkable: true
                    Accessible.checked: selected
                    Accessible.description: !available ? (modelData.toolTip || "")
                                          : selected ? root.currentDescription : ""

                    onClicked: {
                        if (!selected && available)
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
                            root.moveTo(root.edge(1))
                            break
                        case Qt.Key_End:
                            root.moveTo(root.edge(-1))
                            break
                        case Qt.Key_Return:
                        case Qt.Key_Enter:
                            segment.clicked()
                            break
                        case Qt.Key_Tab:
                            // Tab with Shift (from some virtual keyboards)
                            // leaves backward, as Backtab does.
                            root.leave(!(event.modifiers & Qt.ShiftModifier))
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
                        color: segment.selected ? (root.track === "surface" ? root.pal.sunk2
                                                                            : root.pal.surface)
                             : !segment.available || !segment.hovered ? "transparent"
                             : root.track === "sunk2" ? root.pal.line
                             : root.track === "surface" ? root.pal.sunk : root.pal.sunk2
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
                        cursorShape: segment.available ? Qt.PointingHandCursor : Qt.ArrowCursor
                    }

                    TooltipLoader {
                        owner: segment
                        pal: root.pal
                        text: segment.modelData.toolTip || ""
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
