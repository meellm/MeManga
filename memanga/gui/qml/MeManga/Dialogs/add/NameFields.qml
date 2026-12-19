pragma ComponentBehavior: Bound
// "Find it for me" (App.addManga.name): the series name, then by what was
// found: the hint, placeholder rows while looking it up, the matches, the
// "nothing found" box with its "paste a link", or the picked series with
// its sources. The field starts from the typed name and reports edits.
// Keys: Down from the field enters the matches; Up from the first one
// returns; Enter or Space picks. Rows already in the library are skipped.
import QtQuick
import QtQuick.Templates as T
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

Column {
    id: root

    required property Scheme pal
    required property AddMangaViewModel vm
    readonly property AddByNameViewModel name: vm.name
    readonly property alias nameField: nameField
    readonly property string phase: name.state
    readonly property int found: name.matches.count

    // The next row from `from` in direction `by` that can be picked, or -1.
    function pickable(from, by) {
        for (let row = from + by; row >= 0 && row < root.found; row += by) {
            if (!root.name.matches.get(row).inLibrary)
                return row
        }
        return -1
    }

    function enterList() {
        if (matchList.visible && root.pickable(-1, 1) >= 0)
            matchList.forceActiveFocus(Qt.TabFocusReason)
    }

    function pick(row) {
        root.name.pickMatch(row)
        nameField.forceActiveFocus()
    }

    spacing: 12

    Column {
        width: root.width
        spacing: 6

        FieldLabel {
            pal: root.pal
            text: qsTr("Title")
        }

        TextField {
            id: nameField

            objectName: "addName"
            width: parent.width
            pal: root.pal
            label: qsTr("Manga name")
            shape: "field"
            size: "m"
            fill: "surface"
            font: Theme.sans(15)
            placeholderText: qsTr("Type a manga name…")
            Component.onCompleted: text = root.name.query
            onTextEdited: root.name.setQuery(text)
            Keys.onDownPressed: root.enterList()
        }
    }

    Label {
        objectName: "addNameHint"
        width: root.width
        visible: root.phase === "idle"
        pal: root.pal
        tone: "ink3"
        font: Theme.sans(13)
        lineHeightMode: Text.FixedHeight
        lineHeight: 19.5
        wrapMode: Text.WordWrap
        text: qsTr("MeManga looks the title up on every source, then picks the most complete one "
                   + "as primary and a second one as backup. You can change both later.")
    }

    Column {
        objectName: "addNameSearching"
        width: root.width
        visible: root.phase === "searching" && root.found === 0
        spacing: 2

        Accessible.role: Accessible.StaticText
        Accessible.name: qsTr("Looking up the title")

        Repeater {
            model: 3

            Item {
                width: root.width
                height: 62

                Rectangle {
                    x: 10
                    y: 8
                    width: 32
                    height: 46
                    radius: 6
                    color: root.pal.sunk
                }

                Column {
                    x: 54
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 8

                    Rectangle {
                        width: root.width * 0.45
                        height: 12
                        radius: 6
                        color: root.pal.sunk
                    }

                    Rectangle {
                        width: root.width * 0.3
                        height: 10
                        radius: 5
                        color: root.pal.sunk
                    }
                }
            }
        }
    }

    ListView {
        id: matchList

        objectName: "addMatches"
        width: root.width
        height: Math.min(contentHeight, 244)
        // The model's count: the view's own is announced only when it lays out.
        visible: root.found > 0 && (root.phase === "matches" || root.phase === "searching")
        model: root.name.matches
        spacing: 2
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        activeFocusOnTab: true
        currentIndex: -1

        Accessible.role: Accessible.List
        Accessible.name: qsTr("Series found")

        onActiveFocusChanged: {
            if (activeFocus && (currentIndex < 0 || root.name.matches.get(currentIndex).inLibrary))
                currentIndex = root.pickable(-1, 1)
        }

        Keys.onPressed: event => {
            if (event.key === Qt.Key_Down) {
                const next = root.pickable(matchList.currentIndex, 1)
                if (next >= 0)
                    matchList.currentIndex = next
            } else if (event.key === Qt.Key_Up) {
                const previous = root.pickable(matchList.currentIndex, -1)
                if (previous >= 0)
                    matchList.currentIndex = previous
                else
                    nameField.forceActiveFocus(Qt.TabFocusReason)
            } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter
                       || event.key === Qt.Key_Space) {
                if (matchList.currentIndex >= 0)
                    root.pick(matchList.currentIndex)
            } else {
                return
            }
            event.accepted = true
        }

        delegate: MatchRow {
            required property int index

            objectName: "matchRow"
            width: ListView.view ? ListView.view.width : 0
            pal: root.pal
            current: ListView.isCurrentItem && matchList.activeFocus
            onClicked: root.pick(index)
        }

        T.ScrollBar.vertical: ScrollBar {
            pal: root.pal
        }
    }

    Rectangle {
        objectName: "addNoMatch"
        width: root.width
        height: noMatch.implicitHeight + 24
        visible: root.phase === "none"
        radius: 14
        color: root.pal.sunk

        Accessible.role: Accessible.AlertMessage
        // Why nothing was found when the search could not answer (no
        // source, offline, the sites failing), else that nothing matched.
        Accessible.name: root.name.noneText !== "" ? root.name.noneText
                                                 : qsTr("No series found under that name.")

        Flow {
            id: noMatch

            x: 14
            y: 12
            width: parent.width - 28
            spacing: 4

            Label {
                objectName: "addNoMatchText"
                width: Math.min(implicitWidth, noMatch.width)
                pal: root.pal
                tone: "ink2"
                font: Theme.sans(13)
                wrapMode: Text.WordWrap
                text: root.name.noneText !== ""
                      ? qsTr("%1 Or").arg(root.name.noneText)
                      : qsTr("No series found under that name. Try another spelling, or")
                Accessible.ignored: true
            }

            Row {
                LinkButton {
                    objectName: "addNoMatchLink"
                    pal: root.pal
                    px: 13
                    topPadding: 0
                    bottomPadding: 0
                    text: qsTr("paste a link")
                    onClicked: root.vm.toLink()
                }

                Label {
                    pal: root.pal
                    tone: "ink2"
                    font: Theme.sans(13)
                    text: "."
                    Accessible.ignored: true
                }
            }
        }
    }

    PickCard {
        width: root.width
        visible: root.phase === "picking" || root.phase === "picked"
        pal: root.pal
        name: root.name
        onChangeClicked: {
            root.name.clearPick()
            nameField.forceActiveFocus(Qt.TabFocusReason)
        }
        onChooseClicked: root.vm.chooseMyself()
    }
}
