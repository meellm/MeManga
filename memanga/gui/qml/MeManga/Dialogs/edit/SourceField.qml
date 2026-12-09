// A series address in "Edit series": the field, then a row with what the
// address was judged to be and "Find a source…". The field starts from
// `startText` and reports typing through `edited`; it is never bound to
// the draft (a found address is written into `input` by the dialog).
// `compact` is the backup card's smaller field, without a visible label.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property string label
    property bool compact: false
    property string startText: ""
    property string note: ""
    property string tone: "ink3" // ink3, accent or red
    property string fieldName: ""
    property string noteName: ""
    property string linkName: ""
    readonly property alias input: input
    readonly property alias findLink: findLink

    signal edited(string text)
    signal findRequested(Item link)

    spacing: 6

    // The field's visible label (as the add dialog's FieldLabel, which
    // this folder cannot see); the field carries the accessible name.
    Label {
        visible: !root.compact
        pal: root.pal
        font: Theme.sans(13, Font.DemiBold)
        text: root.label
        Accessible.ignored: true
    }

    Column {
        width: root.width
        spacing: root.compact ? 9 : 7

        TextField {
            id: input

            objectName: root.fieldName
            width: parent.width
            pal: root.pal
            label: root.label
            shape: "field"
            size: "m"
            fill: "surface"
            cornerRadius: root.compact ? 12 : 14
            topPadding: root.compact ? 11 : 12
            bottomPadding: root.compact ? 11 : 12
            leftPadding: root.compact ? 14 : 16
            rightPadding: root.compact ? 14 : 16
            font: Theme.mono(13)
            placeholderText: "https://…"
            inputMethodHints: Qt.ImhUrlCharactersOnly | Qt.ImhNoAutoUppercase
            Component.onCompleted: text = root.startText
            onTextEdited: root.edited(text)
        }

        Item {
            width: parent.width
            height: Math.max(note.implicitHeight, findLink.implicitHeight)

            Label {
                id: note

                objectName: root.noteName
                width: parent.width - findLink.width - 12
                pal: root.pal
                tone: root.tone
                font: Theme.sans(12.5, Font.Medium)
                wrapMode: Text.WordWrap
                text: root.note
                Accessible.role: root.tone === "red" ? Accessible.AlertMessage
                                                     : Accessible.StaticText
                Accessible.name: text
            }

            LinkButton {
                id: findLink

                objectName: root.linkName
                anchors.right: parent.right
                pal: root.pal
                px: 12.5
                weight: Font.DemiBold
                text: qsTr("Find a source…")
                Accessible.description: root.label
                onClicked: root.findRequested(findLink)
            }
        }
    }
}
