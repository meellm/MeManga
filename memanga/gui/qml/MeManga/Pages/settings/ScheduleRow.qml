// "System schedule" on the Advanced tab: whether the system's scheduler
// holds a MeManga check. Under the label, the explanation until a result
// exists, then the last result in its tone (each one announced). "Status"
// asks (it reads "Checking…" meanwhile); "Remove" is present while the
// last answer found a schedule MeManga manages.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

SettingRow {
    id: root

    required property AdvancedSettings a
    readonly property string resultText: a ? a.scheduleText : ""

    label: qsTr("System schedule")
    control: statusButton
    hintItems: Label {
        objectName: "settingsScheduleResult"
        width: parent ? parent.width : 0
        pal: root.pal
        tone: root.resultText !== "" && root.a ? root.a.scheduleTone : "ink3"
        font: Theme.sans(12.5)
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.resultText !== "" ? root.resultText
                                     : qsTr("Shows whether your system's scheduler holds a "
                                            + "MeManga check.")
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }
    onResultTextChanged: {
        if (root.visible && resultText !== "")
            Accessible.announce(resultText)
    }

    RowButton {
        id: statusButton

        objectName: "settingsScheduleStatus"
        pal: root.pal
        text: root.a ? root.a.statusLabel : ""
        onClicked: root.a.scheduleStatus()
    }

    RowButton {
        objectName: "settingsScheduleRemove"
        pal: root.pal
        visible: root.a !== null && root.a.canRemove
        text: qsTr("Remove")
        onClicked: root.a.removeSchedule()
    }
}
