// A new source in "Scrapers updated": the domain, its language and an
// "Include in search" switch showing whether search uses it now. Padding
// 9 / 0, 10 apart, a 1 px line under every row but the last. A refused
// change puts the switch back (it follows `included`).
import QtQuick
import MeManga.Controls
import MeManga.Theme

Item {
    id: root

    property Scheme pal: Theme.palette
    property string domain: ""
    property string language: ""
    property bool included: false
    property bool last: false

    signal switched(string domain, bool included)

    objectName: "addedRow"
    height: 9 + Math.max(domainLabel.implicitHeight, toggle.height) + 9 + (last ? 0 : 1)

    Label {
        id: domainLabel

        objectName: "addedDomain"
        y: 9 + (root.height - (root.last ? 0 : 1) - 18 - height) / 2
        width: Math.max(0, (languageLabel.text !== "" ? languageLabel.x : toggle.x) - 10)
        pal: root.pal
        font: Theme.mono(13, Font.Medium)
        elide: Text.ElideMiddle
        text: root.domain
    }

    Label {
        id: languageLabel

        objectName: "addedLanguage"
        x: toggle.x - 10 - width
        y: 9 + (root.height - (root.last ? 0 : 1) - 18 - height) / 2
        visible: text !== ""
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(12)
        text: root.language
    }

    Toggle {
        id: toggle

        objectName: "addedToggle"
        x: root.width - width
        y: 9 + (root.height - (root.last ? 0 : 1) - 18 - height) / 2
        pal: root.pal
        label: root.language !== "" ? qsTr("Include %1 in search, %2").arg(root.domain)
                                                                     .arg(root.language)
                                    : qsTr("Include %1 in search").arg(root.domain)
        checked: root.included
        onToggled: {
            root.switched(root.domain, toggle.checked)
            toggle.checked = Qt.binding(() => root.included)
        }
    }

    Hairline {
        visible: !root.last
        y: root.height - 1
        width: root.width
        pal: root.pal
        tone: "sunk2"
    }
}
