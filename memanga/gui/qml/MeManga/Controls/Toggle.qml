// An on/off switch, 36 x 22. The visible label is the owner's; `label` is
// the accessible name. Decorative toggles (inside a menu item) only show a
// state: no focus, no name.
import QtQuick
import QtQuick.Templates as T
import MeManga.Theme

T.Switch {
    id: root

    required property string label
    property Scheme pal: Theme.palette
    property bool decorative: false

    padding: 0
    spacing: 0
    implicitWidth: 36
    implicitHeight: 22
    focusPolicy: decorative ? Qt.NoFocus : Qt.StrongFocus
    hoverEnabled: !decorative
    opacity: enabled || decorative ? 1 : Theme.disabledOpacity

    Accessible.role: Accessible.CheckBox
    Accessible.name: label
    Accessible.checkable: true
    Accessible.checked: checked
    Accessible.ignored: decorative

    // Return and Enter change it as Space does, with one toggled() each.
    Keys.onReturnPressed: root.userToggle()
    Keys.onEnterPressed: root.userToggle()

    function userToggle() {
        root.toggle()
        root.toggled()
    }

    indicator: Rectangle {
        objectName: "toggleTrack"
        width: 36
        height: 22
        radius: 11
        color: root.checked ? root.pal.accent : root.pal.off

        Behavior on color {
            ColorAnimation { duration: Theme.durFast }
        }

        Rectangle {
            objectName: "toggleThumb"
            width: 18
            height: 18
            radius: 9
            y: 2
            x: root.checked ? 16 : 2
            color: root.pal.thumb

            Behavior on x {
                NumberAnimation { duration: Theme.durFast }
            }
        }
    }

    contentItem: Item {}

    HoverHandler {
        enabled: !root.decorative
        cursorShape: Qt.PointingHandCursor
    }

    FocusRing {
        pal: root.pal
        active: root.visualFocus
        cornerRadius: 11
    }
}
