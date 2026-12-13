// The download format (prototype .format-switch): a pill switch of PDF,
// EPUB, CBZ, ZIP and Images, as wide as its segments and wrapping them
// when narrower. While "Images" is chosen, the image type 8 px under it;
// while Kindle delivery meets a format Kindle refuses, the reason (amber).
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property GeneralSettings g

    objectName: "formatSwitch"
    spacing: 8

    Segmented {
        objectName: "settingsFormat"
        width: Math.min(implicitWidth, root.width)
        pal: root.pal
        label: qsTr("Download format")
        pill: true
        track: "sunk"
        trackPadding: 4
        wrap: true
        segmentPadH: 18
        segmentPadV: 8
        model: root.g ? root.g.formatChoices : []
        value: root.g ? root.g.formatChoice : ""
        onPicked: value => root.g.setFormat(value)
    }

    Row {
        objectName: "settingsImageLine"
        visible: root.g !== null && root.g.showImageTypes
        spacing: 12

        Label {
            anchors.verticalCenter: parent.verticalCenter
            pal: root.pal
            tone: "ink2"
            font: Theme.sans(13)
            text: qsTr("Image type")
            Accessible.ignored: true
        }

        Segmented {
            objectName: "settingsImageType"
            pal: root.pal
            label: qsTr("Image type")
            compact: true
            segmentPadH: 12
            segmentPadV: 6
            model: root.g ? root.g.imageChoices : []
            value: root.g ? root.g.imageChoice : ""
            onPicked: value => root.g.setImageType(value)
        }
    }

    Label {
        objectName: "settingsFormatNote"
        visible: text !== ""
        width: root.width
        pal: root.pal
        tone: "amber"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.g ? root.g.formatNote : ""
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }
}
