pragma ComponentBehavior: Bound
// A modal dialog: rounded panel over a scrim, serif title, close button,
// a body that scrolls when tall, and a right-aligned footer of buttons.
// Esc, the close button and (with closeOnOutside) a press outside close it
// and emit rejected(); accept() or Enter in the body emit accepted(). With
// ownsClose, Esc and the close button only emit closeAsked(): the dialog
// decides (an install that runs is cancelled first). Without closeShown
// there is no close button (a wait nothing but its end may close).
import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T
import MeManga.Theme

T.Popup {
    id: root

    property Scheme pal: Theme.palette
    property string title: ""
    property real panelWidth: 540
    property real titlePx: 34
    property bool closeOnOutside: false // only for dialogs with nothing to lose
    property bool ownsClose: false
    property bool closeShown: true
    property bool primaryEnabled: true // whether Enter may accept
    property Item initialFocusItem: null // default: the close button
    default property alias content: body.data
    property alias footer: footerRow.data

    // accepted() was emitted for this opening (then closing does not reject).
    property bool acceptedThisOpening: false

    signal accepted()
    signal rejected()
    signal closeAsked()

    // Accept this opening: accepted() is emitted and the dialog closes
    // without rejected().
    function accept() {
        root.acceptedThisOpening = true
        root.accepted()
        root.close()
    }

    modal: true
    focus: true
    popupType: T.Popup.Item
    parent: T.Overlay.overlay
    anchors.centerIn: parent
    width: parent ? Math.min(panelWidth, parent.width - 32) : panelWidth
    height: parent ? Math.min(implicitHeight, parent.height - 32) : implicitHeight
    implicitHeight: contentItem.implicitHeight + topPadding + bottomPadding
    topPadding: 26
    leftPadding: 28
    rightPadding: 28
    bottomPadding: 22
    closePolicy: ownsClose ? T.Popup.NoAutoClose
                           : closeOnOutside ? T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutside
                                            : T.Popup.CloseOnEscape

    onAccepted: root.acceptedThisOpening = true
    onAboutToShow: root.acceptedThisOpening = false
    // Popup focus shows no ring for a pointer-opened dialog; Tab shows it.
    onOpened: {
        const target = root.initialFocusItem ? root.initialFocusItem : closeButton
        target.forceActiveFocus(Qt.PopupFocusReason)
    }
    onClosed: {
        if (!root.acceptedThisOpening)
            root.rejected()
    }

    T.Overlay.modal: Rectangle {
        color: root.pal.scrim
    }

    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.durFast }
    }

    exit: Transition {
        NumberAnimation { property: "opacity"; from: 1; to: 0; duration: Theme.durFast }
    }

    background: Item {
        Repeater {
            model: root.pal.shadowLayers("dialog")

            Shadow {
                required property var modelData

                width: parent ? parent.width : 0
                height: parent ? parent.height : 0
                radius: Metrics.radiusDialog
                blur: modelData.blur
                spread: modelData.spread
                offsetY: modelData.y
                shadowColor: modelData.color
            }
        }

        Rectangle {
            objectName: "dialogPanel"
            anchors.fill: parent
            radius: Metrics.radiusDialog
            antialiasing: true
            color: root.pal.bg
        }
    }

    contentItem: ColumnLayout {
        spacing: 16

        Keys.onReturnPressed: event => root.enterPressed(event)
        Keys.onEnterPressed: event => root.enterPressed(event)
        Keys.onEscapePressed: event => {
            event.accepted = root.ownsClose
            if (root.ownsClose)
                root.closeAsked()
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Heading {
                objectName: "dialogTitle"
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                pal: root.pal
                px: root.titlePx
                text: root.title
                wrapMode: Text.WordWrap
            }

            IconButton {
                id: closeButton

                objectName: "dialogClose"
                visible: root.closeShown
                Layout.alignment: Qt.AlignTop
                pal: root.pal
                shape: "round"
                diameter: 30
                glyph: "close"
                label: qsTr("Close")
                onClicked: root.ownsClose ? root.closeAsked() : root.close()
            }
        }

        // The body's place in the column. The scrolling body reaches
        // `ring` px beyond it on every side and its content sits `ring` px
        // in, so nothing moves and a focus ring at the content's edge
        // stays inside the clip.
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredHeight: body.implicitHeight
            Layout.minimumHeight: Math.min(body.implicitHeight, 48)

            Flickable {
                id: flick

                readonly property real ring: 4

                objectName: "dialogBody"
                anchors.fill: parent
                anchors.margins: -ring
                contentWidth: width
                contentHeight: body.implicitHeight + 2 * ring
                boundsBehavior: Flickable.StopAtBounds
                interactive: contentHeight > height
                clip: true

                Column {
                    id: body

                    x: flick.ring
                    y: flick.ring
                    width: flick.width - 2 * flick.ring
                    spacing: 12
                }
            }
        }

        Row {
            id: footerRow

            Layout.alignment: Qt.AlignRight
            spacing: 10
            visible: children.length > 0
        }
    }

    function enterPressed(event) {
        if (!root.primaryEnabled) {
            event.accepted = false
            return
        }
        root.accept()
    }
}
