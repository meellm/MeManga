pragma ComponentBehavior: Bound
// "Paste a link": the series address with what was detected under it, the
// optional title (the address suggests one) and the backup source card.
// The fields start from the draft and report edits; they are never bound
// to it, so a refresh does not overwrite what is being typed.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property AddMangaViewModel vm
    readonly property alias urlField: urlField

    spacing: 16

    Column {
        width: root.width
        spacing: 6

        FieldLabel {
            pal: root.pal
            text: qsTr("Source URL")
        }

        Column {
            width: parent.width
            spacing: 8

            TextField {
                id: urlField

                objectName: "addUrl"
                width: parent.width
                pal: root.pal
                label: qsTr("Source URL")
                shape: "field"
                size: "m"
                fill: "surface"
                font: Theme.mono(13.5)
                placeholderText: "https://mangadex.org/title/…"
                inputMethodHints: Qt.ImhUrlCharactersOnly | Qt.ImhNoAutoUppercase
                Component.onCompleted: text = root.vm.url
                onTextEdited: root.vm.setUrl(text)
            }

            Callout {
                id: urlCallout

                readonly property string urlState: root.vm.urlState
                readonly property string host: root.vm.host

                objectName: "addUrlCallout"
                width: parent.width
                visible: urlCallout.urlState !== "empty"
                pal: root.pal
                tone: urlCallout.urlState === "ok" ? "accent" : "red"
                text: urlCallout.urlState === "ok" ? qsTr("Detected <b>%1</b>").arg(urlCallout.host)
                    : urlCallout.urlState === "unsupported" ? qsTr("No scraper for this site yet.")
                    : qsTr("Enter the full address of the series page, starting with https://.")
                plainText: urlCallout.urlState === "empty" ? ""
                         : urlCallout.urlState === "ok" ? qsTr("Detected %1").arg(urlCallout.host)
                         : urlCallout.text
                linkText: urlCallout.urlState === "unsupported" ? qsTr("See supported sources") : ""
                onLinkClicked: root.vm.seeSources()
            }
        }
    }

    Column {
        width: root.width
        spacing: 6

        FieldLabel {
            pal: root.pal
            text: qsTr("Title")
            note: qsTr("override (optional)")
        }

        TextField {
            id: titleField

            objectName: "addTitle"
            width: parent.width
            pal: root.pal
            label: qsTr("Title")
            shape: "field"
            size: "m"
            fill: "surface"
            font: Theme.sans(14)
            placeholderText: root.vm.shownTitle !== "" ? root.vm.shownTitle
                                                       : root.vm.titlePlaceholder
            Component.onCompleted: text = root.vm.title
            onTextEdited: root.vm.setTitle(text)
        }

        Label {
            objectName: "addTitleProblem"
            width: parent.width
            visible: text !== ""
            pal: root.pal
            tone: "red"
            font: Theme.sans(12.5)
            wrapMode: Text.WordWrap
            text: root.vm.titleProblem
        }
    }

    BackupCard {
        width: root.width
        pal: root.pal
        vm: root.vm
    }
}
