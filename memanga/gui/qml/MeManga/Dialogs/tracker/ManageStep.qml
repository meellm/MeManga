pragma ComponentBehavior: Bound
// The tracker dialog's "link_manage" step: the linked series' card (its
// cover, title, the chapter and status stored from the tracker, and when
// it was last synced with the tracker's id), the state line, and the
// actions: "Sync now" (or "Connect {name}" when the tracker is not
// connected), "Open on {name}", and "Unlink" at the right edge.
import QtQuick
import MeManga.Backend
import MeManga.Controls
import MeManga.Theme

StepBody {
    id: root

    required property TrackerLinksFlow links
    readonly property var card: links ? links.card : ({})

    firstControl: root.card.connected ? syncPill : connectPill

    // The action pills: 13.5 px DemiBold, 9 / 16.
    component ActionPill: PillButton {
        pal: root.pal
        px: 13.5
        weight: Font.DemiBold
        sidePadding: 16
        vertPadding: 9
    }

    Card {
        objectName: "linkCard"
        width: parent.width
        height: Math.max(cover.height, info.height) + 28
        pal: root.pal
        radius: 20

        Accessible.role: Accessible.Grouping
        Accessible.name: root.card.title ?? ""

        Cover {
            id: cover

            x: 16
            y: 14
            width: 40
            height: 58
            radius: 7
            shadow: false
            pal: root.pal
            covers: App.covers
            coverKey: {
                App.covers.revision // a cover that arrives changes the key
                return App.covers.key(root.card.coverUrl ?? "")
            }
            hue: App.covers.hue(root.card.title ?? "")
            letter: App.covers.letter(root.card.title ?? "")
            name: ""
        }

        Column {
            id: info

            x: cover.x + cover.width + 12
            width: Math.max(0, parent.width - x - 16)
            anchors.verticalCenter: parent.verticalCenter

            Label {
                objectName: "linkTitle"
                width: parent.width
                pal: root.pal
                font: Theme.sans(16, Font.DemiBold)
                elide: Text.ElideRight
                text: root.card.title ?? ""
            }

            Label {
                objectName: "linkLine"
                width: parent.width
                topPadding: 3
                pal: root.pal
                tone: "ink2"
                font: Theme.sans(12.5)
                wrapMode: Text.Wrap
                elide: Text.ElideNone
                text: root.card.line ?? ""
            }

            Label {
                objectName: "linkSynced"
                visible: text !== ""
                width: parent.width
                topPadding: 2
                pal: root.pal
                tone: "ink3"
                font: Theme.sans(12)
                text: root.card.synced ?? ""
            }
        }
    }

    Label {
        objectName: "linkState"
        visible: text !== ""
        width: parent.width
        pal: root.pal
        tone: "ink2"
        font: Theme.sans(12.5)
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        text: root.card.state ?? ""
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }

    Item {
        width: parent.width
        height: Math.max(actions.height, unlink.height)

        Flow {
            id: actions

            width: Math.max(0, parent.width - unlink.width - 8)
            spacing: 8

            ActionPill {
                id: syncPill

                objectName: "linkSync"
                visible: root.card.connected === true
                fill: "sunk2"
                text: qsTr("Sync now")
                Accessible.description: qsTr("Read every connected tracker and review the changes")
                onClicked: root.links.syncNow()
            }

            ActionPill {
                id: connectPill

                objectName: "linkConnect"
                visible: root.card.connected === false
                variant: "primary"
                text: root.card.connectLabel ?? ""
                onClicked: root.links.connectFirst()
            }

            ActionPill {
                objectName: "linkOpen"
                fill: "sunk2"
                text: root.card.openLabel ?? ""
                onClicked: root.links.openSite()
            }
        }

        ActionPill {
            id: unlink

            objectName: "linkUnlink"
            anchors.right: parent.right
            variant: "dangerSoft"
            text: qsTr("Unlink")
            Accessible.description: qsTr("Unlink %1 from %2 (asks first)")
                                    .arg(root.card.title ?? "").arg(root.links.name)
            onClicked: root.links.askUnlink()
        }
    }
}
