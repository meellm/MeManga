// A tile of the grid (a row of App.sources.supported): the domain over its
// language and notes, and the switch that includes the source in search
// (none for a source a search cannot use). Sunk, radius 16, padding
// 12 / 16, 12 between the text and the switch. The switch shows the
// model's value: after a click it follows the saved value. The grid is
// one tab stop; the current tile shows the focus ring.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property string domain
    required property string subText
    required property bool on
    required property bool canToggle
    required property bool adult
    required property string a11yName
    required property int index
    property Scheme pal: Theme.palette
    required property SourcesViewModel vm
    property bool current: false

    objectName: "sourceTile"
    radius: 16
    color: pal.sunk

    Accessible.role: canToggle ? Accessible.CheckBox : Accessible.StaticText
    Accessible.name: a11yName
    Accessible.checkable: canToggle
    Accessible.checked: canToggle && on
    // The grid keeps the keyboard focus; the current tile reports it.
    Accessible.focusable: true
    Accessible.focused: current
    Accessible.selectable: true
    Accessible.selected: current

    Column {
        x: 16
        anchors.verticalCenter: parent.verticalCenter
        width: Math.max(0, (toggle.visible ? toggle.x - 12 : root.width - 16) - x)
        spacing: 3

        Label {
            objectName: "tileDomain"
            width: parent.width
            pal: root.pal
            font: Theme.mono(13, Font.Medium)
            elide: Text.ElideRight
            text: root.domain
        }

        Label {
            objectName: "tileSub"
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12)
            elide: Text.ElideRight
            text: root.subText
        }
    }

    Toggle {
        id: toggle

        objectName: "sourceToggle"
        visible: root.canToggle
        x: root.width - 16 - width
        anchors.verticalCenter: parent.verticalCenter
        pal: root.pal
        // The grid takes the keys; the switch is for the pointer.
        focusPolicy: Qt.NoFocus
        Accessible.ignored: true
        label: root.domain
        checked: root.on
        onToggled: {
            if (root.vm)
                root.vm.setOn(root.domain, toggle.checked)
            toggle.checked = Qt.binding(() => root.on)
        }
    }

    FocusRing {
        anchors.fill: parent
        pal: root.pal
        active: root.current
        cornerRadius: root.radius
    }
}
