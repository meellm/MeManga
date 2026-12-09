// A section title that opens and closes what follows it (the Trackers
// tab's "Advanced"): the serif title, 26 px, a 16 px chevron after it
// (right while closed, down while open) and, only while closed, a hint
// (12.5 px, ink3) on the title's baseline 12 px after the chevron. A
// press, Space and Enter emit toggled().
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    required property Scheme pal
    required property string title
    property string hint: ""
    property bool open: false

    signal toggled()

    implicitHeight: heading.implicitHeight
    height: implicitHeight
    activeFocusOnTab: true

    Accessible.role: Accessible.Button
    Accessible.name: root.title
    Accessible.description: root.open ? qsTr("Expanded") : qsTr("Collapsed")
    Accessible.onPressAction: root.toggled()

    Keys.onSpacePressed: root.toggled()
    Keys.onReturnPressed: root.toggled()
    Keys.onEnterPressed: root.toggled()

    Heading {
        id: heading

        objectName: "disclosureTitle"
        pal: root.pal
        px: 26
        text: root.title
        Accessible.ignored: true
    }

    Icon {
        id: chevron

        objectName: "disclosureChevron"
        x: heading.implicitWidth + 8
        anchors.verticalCenter: heading.verticalCenter
        pal: root.pal
        tone: "ink2"
        size: 16
        name: root.open ? "chevron-down" : "chevron-right"
    }

    Label {
        objectName: "disclosureHint"
        visible: !root.open && root.hint !== ""
        x: chevron.x + chevron.width + 12
        width: Math.max(0, root.width - x)
        anchors.baseline: heading.baseline
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12.5)
        elide: Text.ElideRight
        text: root.hint
        Accessible.ignored: true
    }

    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: root.toggled()
    }

    FocusRing {
        pal: root.pal
        active: root.activeFocus
        cornerRadius: 8
    }
}
