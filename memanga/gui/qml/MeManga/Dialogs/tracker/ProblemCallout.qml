// What went wrong in a tracker step: a red callout above its controls
// (radius 12, 9 / 14 padding, 13 px Medium on red-soft), as the add
// dialog's; absent while there is nothing to say. Plain text; a new
// sentence is announced.
import QtQuick
import MeManga.Controls
import MeManga.Theme

Rectangle {
    id: root

    required property Scheme pal
    property string problem: ""

    objectName: "trackerProblem"
    visible: problem !== ""
    width: parent ? parent.width : 0
    implicitHeight: label.implicitHeight + 18
    height: implicitHeight
    radius: 12
    color: pal.redSoft

    Accessible.role: Accessible.AlertMessage
    Accessible.name: problem

    onProblemChanged: {
        if (root.visible && root.problem !== "")
            root.Accessible.announce(root.problem)
    }

    Label {
        id: label

        x: 14
        y: 9
        width: root.width - 28
        pal: root.pal
        tone: "red"
        font: Theme.sans(13, Font.Medium)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.problem
        Accessible.ignored: true
    }
}
