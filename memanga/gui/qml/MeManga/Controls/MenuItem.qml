// One menu row: optional radio mark, text, shortcut hint and a decorative
// toggle. Disabled rows stay fully opaque in ink3; a radio row that is not
// the chosen one is in ink2.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.MenuItem {
    id: root

    property Scheme pal: Theme.palette
    property string hint: "" // shortcut hint, right aligned
    property bool chosen: false // the row's mark; set by the owner
    property bool radio: false // leading radio mark showing `chosen`
    property bool withToggle: false // trailing switch showing `chosen`
    property bool danger: false

    topPadding: 7
    bottomPadding: 7
    leftPadding: 10
    rightPadding: 10
    spacing: 10
    hoverEnabled: true
    implicitWidth: ListView.view ? ListView.view.width : 248
    implicitHeight: Math.max(contentItem.implicitHeight, 22) + topPadding + bottomPadding
    checkable: radio || withToggle
    checked: chosen // a click flips it; onToggled gives it back to the owner

    Accessible.role: radio ? Accessible.RadioButton
                   : withToggle ? Accessible.CheckBox
                   : Accessible.MenuItem
    Accessible.name: text

    onToggled: checked = Qt.binding(() => root.chosen)
    // Return and Enter trigger the row as Space does, on every platform.
    Keys.onReturnPressed: root.activate()
    Keys.onEnterPressed: root.activate()

    function activate() {
        root.clicked()
    }

    background: Rectangle {
        objectName: "menuItemFill"
        radius: 9
        color: (root.highlighted || root.hovered) && root.enabled ? root.pal.sunk2 : "transparent"
    }

    contentItem: Item {
        implicitWidth: row.implicitWidth
        implicitHeight: row.implicitHeight

        Row {
            id: row

            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: root.spacing

            RadioDot {
                objectName: "menuRadio"
                anchors.verticalCenter: parent.verticalCenter
                pal: root.pal
                checked: root.checked
                visible: root.radio
            }

            // Fills what the radio mark and the trailing part leave.
            Label {
                objectName: "menuText"
                anchors.verticalCenter: parent.verticalCenter
                width: Math.max(0, row.width - (root.radio ? 14 + root.spacing : 0)
                                - (trailing.width > 0 ? trailing.width + root.spacing : 0))
                pal: root.pal
                text: root.text
                font: Theme.sans(13.5)
                color: !root.enabled ? root.pal.ink3
                     : root.danger ? root.pal.red
                     : root.radio && !root.checked ? root.pal.ink2 : root.pal.ink
                Accessible.ignored: true
            }

            Row {
                id: trailing

                anchors.verticalCenter: parent.verticalCenter
                spacing: root.spacing

                Mono {
                    objectName: "menuHint"
                    anchors.verticalCenter: parent.verticalCenter
                    pal: root.pal
                    px: 11.5
                    text: root.hint
                    visible: root.hint !== ""
                    Accessible.ignored: true
                }

                Toggle {
                    objectName: "menuToggle"
                    anchors.verticalCenter: parent.verticalCenter
                    pal: root.pal
                    label: ""
                    decorative: true
                    enabled: false
                    checked: root.checked
                    visible: root.withToggle
                }
            }
        }
    }
}
