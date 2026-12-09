// A fixed scraper in "Scrapers updated": a check mark, the domain and,
// for a source of the library, "In your library". Padding 10 / 0, 10
// apart, a 1 px line under every row but the last.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    property Scheme pal: Theme.palette
    property string domain: ""
    property string note: ""
    property bool last: false

    objectName: "fixedRow"
    height: 10 + Math.max(domainLabel.implicitHeight, noteLabel.implicitHeight) + 10
            + (last ? 0 : 1)

    Accessible.role: Accessible.ListItem
    Accessible.name: note !== "" ? qsTr("%1, fixed, %2").arg(domain).arg(note)
                                 : qsTr("%1, fixed").arg(domain)

    Item {
        id: markBox

        width: 14
        height: 14
        y: 10 + (root.height - (root.last ? 0 : 1) - 20 - height) / 2

        Icon {
            objectName: "fixedMark"
            anchors.centerIn: parent
            name: "check"
            pal: root.pal
            size: 13
            color: root.pal.accent
        }
    }

    Label {
        id: domainLabel

        objectName: "fixedDomain"
        x: markBox.width + 10
        y: 10
        width: Math.max(0, (noteLabel.text !== "" ? noteLabel.x - 10 : root.width) - x)
        pal: root.pal
        font: Theme.mono(13, Font.Medium)
        elide: Text.ElideMiddle
        text: root.domain
    }

    Label {
        id: noteLabel

        objectName: "fixedNote"
        x: root.width - width
        y: 10 + (domainLabel.height - height) / 2
        visible: text !== ""
        pal: root.pal
        tone: "accent"
        font: Theme.sans(12, Font.Medium)
        text: root.note
    }

    Hairline {
        visible: !root.last
        y: root.height - 1
        width: root.width
        pal: root.pal
        tone: "sunk2"
    }
}
