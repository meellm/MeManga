// A small heading between menu rows. Not interactive: key navigation
// skips it.
import QtQuick
import MeManga.Theme

Item {
    id: root

    property Scheme pal: Theme.palette
    property string text: ""

    enabled: false
    implicitWidth: ListView.view ? ListView.view.width : 248
    implicitHeight: heading.implicitHeight + 8 + 4

    Accessible.role: Accessible.StaticText
    Accessible.name: text

    Label {
        id: heading

        objectName: "menuSectionText"
        x: 10
        y: 8
        width: parent.width - 20
        pal: root.pal
        text: root.text
        font: Theme.sans(11.5, Font.DemiBold)
        tone: "ink3"
        Accessible.ignored: true
    }
}
