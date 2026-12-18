pragma ComponentBehavior: Bound
// A single-line text field: pill (filters, search) or field (dialogs,
// settings). `label` is the accessible name; `details` (the placeholder by
// default) describes it. Qt hides a password field's name, so there the
// label leads the description.
// Clearable fields show a clear button while there is text, and Esc clears.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.TextField {
    id: root

    required property string label
    property Scheme pal: Theme.palette
    property string shape: "pill" // "pill" or "field"
    property string size: "s" // s, m, l
    property string fill: "sunk" // "sunk", "sunk2" or "surface"
    property bool mono: false // settings values
    property bool elevated: false // card shadow under the field
    property string glyph: "" // leading icon
    property bool clearable: false
    property real cornerRadius: -1 // -1 = the shape and size's
    property string details: placeholderText // read by assistive tools after the name

    readonly property real radius: cornerRadius >= 0 ? cornerRadius
                                 : shape === "pill" ? height / 2 : size === "s" ? 10 : 14
    readonly property bool clearShown: clearable && text !== ""
    readonly property real padV: mono ? 8 : size === "l" ? 15 : size === "m" ? 12 : 8
    readonly property real padH: mono ? 12 : size === "l" ? 22 : size === "m" ? 16 : 14
    readonly property bool secret: echoMode === TextInput.Password
                                   || echoMode === TextInput.PasswordEchoOnEdit
    readonly property string spokenDetails: !secret || label === "" ? details
                                          : details === "" ? label
                                          : qsTr("%1. %2").arg(label).arg(details)

    // Qt 6.8 to 6.10 write the placeholder over the description when an
    // assistive tool starts (and as the field is built while one runs).
    function restoreDetails() {
        root.Accessible.description = Qt.binding(() => root.spokenDetails)
    }

    topPadding: padV
    bottomPadding: padV
    leftPadding: padH + (glyph !== "" ? 22 : 0)
    rightPadding: padH + (clearShown ? 24 : 0)
    font: mono ? Theme.mono(12.5) : size === "l" ? Theme.sans(16)
        : size === "m" ? Theme.sans(15) : Theme.sans(13)
    color: pal.ink
    placeholderTextColor: pal.ink3
    selectionColor: pal.selection
    selectedTextColor: pal.selectionInk
    verticalAlignment: TextInput.AlignVCenter
    renderType: Theme.textRenderType(Screen.devicePixelRatio)
    selectByMouse: true
    hoverEnabled: true
    implicitWidth: 200
    implicitHeight: contentHeight + topPadding + bottomPadding
    opacity: enabled ? 1 : Theme.disabledOpacity

    Accessible.role: Accessible.EditableText
    Accessible.name: label
    Accessible.description: spokenDetails
    Accessible.onDescriptionChanged: {
        if (root.secret && root.Accessible.description !== root.spokenDetails)
            Qt.callLater(root.restoreDetails)
    }

    Keys.onEscapePressed: event => {
        if (root.clearable && root.text !== "")
            root.clear()
        else
            event.accepted = false
    }

    background: Item {
        Repeater {
            model: root.elevated ? root.pal.shadowLayers("card") : []

            Shadow {
                required property var modelData

                width: parent ? parent.width : 0
                height: parent ? parent.height : 0
                radius: root.radius
                blur: modelData.blur
                spread: modelData.spread
                offsetY: modelData.y
                shadowColor: modelData.color
            }
        }

        Rectangle {
            objectName: "fieldFill"
            anchors.fill: parent
            radius: root.radius
            // No border (stated: a Rectangle's border.width reads 1 when unset).
            border.width: 0
            color: root.fill === "surface" ? root.pal.surface
                 : root.fill === "sunk2" ? root.pal.sunk2
                 : root.pal.sunk
        }
    }

    // The Templates field draws no placeholder of its own. It stays while
    // the empty field has focus.
    Label {
        objectName: "fieldPlaceholder"
        x: root.leftPadding
        width: root.width - root.leftPadding - root.rightPadding
        anchors.verticalCenter: parent.verticalCenter
        text: root.placeholderText
        visible: root.length === 0 && root.preeditText === ""
        pal: root.pal
        font: root.font
        color: root.placeholderTextColor
        elide: Text.ElideRight
        Accessible.ignored: true
    }

    Icon {
        objectName: "fieldGlyph"
        x: root.padH
        anchors.verticalCenter: parent.verticalCenter
        name: root.glyph
        visible: root.glyph !== ""
        pal: root.pal
        size: 14
        tone: "ink3"
    }

    IconButton {
        objectName: "fieldClear"
        anchors.right: parent.right
        anchors.rightMargin: root.padH - 4
        anchors.verticalCenter: parent.verticalCenter
        pal: root.pal
        glyph: "close"
        glyphSize: 10
        shape: "round"
        diameter: 20
        label: qsTr("Clear")
        focusPolicy: Qt.NoFocus
        visible: root.clearShown
        onClicked: {
            root.clear()
            root.forceActiveFocus()
        }
    }

    // Text fields show the ring for every focus reason.
    FocusRing {
        pal: root.pal
        active: root.activeFocus
        gap: 1
        cornerRadius: root.radius
    }
}
