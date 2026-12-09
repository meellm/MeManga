// A titled group of settings rows: the title in the serif face, 26 px;
// 10 px below, a surface card (radius 24, card shadow) with the rows,
// 4 px above and below, 20 px at the sides. Hidden when no row is shown.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property string title
    default property alias rows: body.data

    objectName: "settingsSection"
    spacing: 10
    visible: {
        for (let i = 0; i < body.children.length; i++) {
            if (body.children[i].shown !== false)
                return true
        }
        return false
    }

    Heading {
        objectName: "settingsSectionTitle"
        width: parent.width
        pal: root.pal
        px: 26
        text: root.title
        wrapMode: Text.Wrap
        Accessible.role: Accessible.Heading
        Accessible.name: root.title
    }

    Card {
        objectName: "settingsCard"
        width: parent.width
        height: body.height + 8
        pal: root.pal
        radius: 24

        Column {
            id: body

            x: 20
            y: 4
            width: parent.width - 40
            spacing: 0
        }
    }
}
