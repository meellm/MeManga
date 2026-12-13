// A settings row showing a value on a sunk chip (Geist Mono 12.5 px, one
// line, elided at the right; the whole value as tool tip when elided),
// then optional buttons.
import QtQuick
import QtQuick.Templates as T
import MeManga.Controls
import MeManga.Theme

SettingRow {
    id: root

    property string value: ""
    default property alias buttons: extra.data

    control: extra.children.length > 0 ? extra.children[0] : null
    preferredControlsWidth: Math.min(chip.implicitWidth, 320)
                            + (extra.implicitWidth > 0 ? extra.implicitWidth + 16 : 0)

    T.Control {
        id: chip

        objectName: "settingValue"
        width: Math.min(implicitWidth, Math.max(60, root.controlsRoom
                                                     - (extra.implicitWidth > 0
                                                        ? extra.implicitWidth + 16 : 0)))
        topPadding: 7
        bottomPadding: 7
        leftPadding: 12
        rightPadding: 12
        hoverEnabled: true
        implicitWidth: valueText.implicitWidth + leftPadding + rightPadding
        implicitHeight: valueText.implicitHeight + topPadding + bottomPadding
        Accessible.role: Accessible.StaticText
        Accessible.name: root.label + ": " + root.value

        background: Rectangle {
            radius: 10
            color: root.pal.sunk
        }

        contentItem: Mono {
            id: valueText

            pal: root.pal
            px: 12.5
            tone: "ink"
            elide: Text.ElideRight
            text: root.value
            Accessible.ignored: true
        }

        TooltipLoader {
            owner: chip
            pal: root.pal
            text: valueText.truncated ? root.value : ""
        }
    }

    Row {
        id: extra

        spacing: 16
        visible: children.length > 0
    }
}
