// "Where should downloads go?" (App.firstRun): asked once for a new
// library, with its folder filled in. The folder can be typed or chosen
// with the native picker; "Use this folder" with a folder that cannot be
// used says why in the red callout and the dialog stays. Esc, the close
// button and "Keep current folder" keep the folder that was set. Enter in
// the field uses the folder; Enter elsewhere never closes the dialog.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Dialog {
    id: root

    readonly property FirstRunViewModel vm: App.firstRun

    title: qsTr("Where should downloads go?")
    panelWidth: 540
    closeOnOutside: false
    primaryEnabled: false
    initialFocusItem: field

    Connections {
        target: root.vm

        function onChanged() {
            if (field.text !== root.vm.folderText)
                field.text = root.vm.folderText
        }

        function onFolderFocusRequested() {
            field.forceActiveFocus(Qt.OtherFocusReason)
        }
    }

    Column {
        width: parent ? parent.width : 0
        spacing: 14

        StepText {
            objectName: "folderIntro"
            pal: root.pal
            text: qsTr("MeManga saves the chapters you download in this folder, one subfolder per manga.")
        }

        Column {
            width: parent.width
            spacing: 6

            FieldLabel {
                pal: root.pal
                text: qsTr("Download folder")
            }

            Row {
                width: parent.width
                spacing: 8

                TextField {
                    id: field

                    objectName: "folderField"
                    width: parent.width - browse.width - parent.spacing
                    pal: root.pal
                    label: qsTr("Download folder")
                    shape: "field"
                    size: "m"
                    fill: "surface"
                    font: Theme.mono(14)
                    inputMethodHints: Qt.ImhNoAutoUppercase | Qt.ImhNoPredictiveText
                    Component.onCompleted: text = root.vm.folderText
                    onTextEdited: root.vm.setFolderText(text)
                    onAccepted: root.vm.useFolder()
                }

                PillButton {
                    id: browse

                    objectName: "folderBrowse"
                    anchors.verticalCenter: field.verticalCenter
                    pal: root.pal
                    fill: "sunk2"
                    px: 14
                    weight: Font.Medium
                    sidePadding: 20
                    vertPadding: 11
                    text: qsTr("Browse…")
                    Accessible.description: qsTr("Choose the download folder")
                    onClicked: root.vm.browseFolder()
                }
            }
        }

        ProblemCallout {
            objectName: "folderProblem"
            pal: root.pal
            problem: root.vm.folderProblem
        }

        Label {
            objectName: "folderHint"
            width: parent.width
            pal: root.pal
            tone: "ink3"
            font: Theme.sans(12.5)
            wrapMode: Text.Wrap
            text: qsTr("You can change it later in Settings → General.")
        }
    }

    footer: [
        PillButton {
            objectName: "folderKeep"
            pal: root.pal
            fill: "sunk2"
            px: 14
            weight: Font.Medium
            sidePadding: 20
            vertPadding: 11
            text: qsTr("Keep current folder")
            onClicked: root.close()
        },
        PillButton {
            objectName: "folderUse"
            pal: root.pal
            variant: "primary"
            px: 14
            weight: Font.DemiBold
            sidePadding: 22
            vertPadding: 11
            text: qsTr("Use this folder")
            onClicked: root.vm.useFolder()
        }
    ]
}
