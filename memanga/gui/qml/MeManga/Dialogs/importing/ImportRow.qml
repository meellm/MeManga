pragma ComponentBehavior: Bound
// One series of the import list, 60 high: the tick box (its place kept
// when the row has none), the cover, the title with an "Auto" badge over
// the row's state, the source at the right and the pencil that opens the
// row's editor. A row without a box (kept, already in the library or
// skipped) is drawn at 55 %. The row is one accessible item; its
// description reads every cell.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property int index
    required property string rowKey
    required property string name
    required property string meta
    required property string metaTone
    required property string sourceText
    required property string sourceTone
    required property bool hasBox
    required property bool ticked
    required property bool dimmed
    required property bool autoOn
    required property string hueTitle
    required property string sentence
    property bool current: false
    property bool focused: false

    signal rowPressed(int index, string key, bool hasBox)
    signal rowOpened(int index, string key)

    objectName: "importRow_" + index
    width: ListView.view ? ListView.view.width : 0
    height: 60
    opacity: dimmed ? 0.55 : 1

    Accessible.role: hasBox ? Accessible.CheckBox : Accessible.ListItem
    Accessible.name: name
    Accessible.description: sentence
    Accessible.checkable: hasBox
    Accessible.checked: hasBox && ticked
    Accessible.selected: current

    Rectangle {
        objectName: "importRowFill"
        anchors.fill: parent
        radius: 14
        color: root.current || area.containsMouse ? root.pal.sunk : "transparent"
    }

    MouseArea {
        id: area

        anchors.fill: parent
        hoverEnabled: true
        onClicked: root.rowPressed(root.index, root.rowKey, root.hasBox)
        onDoubleClicked: root.rowOpened(root.index, root.rowKey)
    }

    Rectangle {
        objectName: "importTick"
        x: 10
        y: (root.height - height) / 2
        width: 16
        height: 16
        radius: 5
        visible: root.hasBox
        border.width: root.ticked ? 0 : 1.5
        border.color: root.pal.off
        color: root.ticked ? root.pal.accent : "transparent"

        Icon {
            anchors.centerIn: parent
            name: "check"
            pal: root.pal
            size: 10
            color: root.pal.accentInk
            visible: root.ticked
        }
    }

    Cover {
        id: cover

        objectName: "importCover"
        x: 10 + 16 + 12
        y: (root.height - height) / 2
        width: 30
        height: 44
        radius: 6
        shadow: false
        pal: root.pal
        covers: App.covers
        hue: App.covers.hue(root.hueTitle)
        letter: App.covers.letter(root.hueTitle)
    }

    Item {
        objectName: "importRowText"
        x: cover.x + cover.width + 12
        y: (root.height - height) / 2
        width: Math.max(0, source.x - 12 - x)
        height: title.height + 2 + metaLabel.height

        Label {
            id: title

            objectName: "importRowTitle"
            width: Math.min(implicitWidth, parent.width - (badge.visible ? badge.width + 6 : 0))
            pal: root.pal
            font: Theme.sans(14, Font.DemiBold)
            text: root.name
            Accessible.ignored: true
        }

        Rectangle {
            id: badge

            objectName: "importAutoBadge"
            x: title.width + 6
            y: (title.height - height) / 2
            visible: root.autoOn
            width: autoText.implicitWidth + 12
            height: autoText.implicitHeight + 2
            radius: height / 2
            color: root.pal.accentSoft

            Label {
                id: autoText

                anchors.centerIn: parent
                pal: root.pal
                tone: "accent"
                font: Theme.sans(10.5, Font.DemiBold)
                text: qsTr("Auto")
                Accessible.ignored: true
            }
        }

        Label {
            id: metaLabel

            objectName: "importRowMeta"
            y: title.height + 2
            width: parent.width
            pal: root.pal
            tone: root.metaTone
            font: Theme.sans(12)
            text: root.meta
            Accessible.ignored: true
        }
    }

    Mono {
        id: source

        objectName: "importRowSource"
        x: edit.x - 12 - width
        y: (root.height - height) / 2
        width: Math.min(implicitWidth, 180)
        pal: root.pal
        px: 12
        weight: Font.Medium
        tone: root.sourceTone
        text: root.sourceText
        Accessible.ignored: true
    }

    IconButton {
        id: edit

        objectName: "importRowEdit_" + root.index
        x: root.width - 10 - width
        y: (root.height - height) / 2
        pal: root.pal
        shape: "round"
        diameter: 28
        glyph: "pencil"
        glyphSize: 16
        label: qsTr("Edit %1").arg(root.name)
        focusPolicy: Qt.NoFocus
        onClicked: root.rowOpened(root.index, root.rowKey)
    }

    FocusRing {
        pal: root.pal
        active: root.current && root.focused
        cornerRadius: 14
    }
}
