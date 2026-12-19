// A field's visible label, 13 px DemiBold, with an optional lighter note
// after it ("override (optional)"). The field itself carries the
// accessible name, so the label is not read twice.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Row {
    id: root

    required property Scheme pal
    required property string text
    property string note: ""

    spacing: 4

    Label {
        objectName: "fieldLabelText"
        pal: root.pal
        font: Theme.sans(13, Font.DemiBold)
        text: root.text
        Accessible.ignored: true
    }

    Label {
        objectName: "fieldLabelNote"
        visible: root.note !== ""
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(13)
        text: root.note
        Accessible.ignored: true
    }
}
