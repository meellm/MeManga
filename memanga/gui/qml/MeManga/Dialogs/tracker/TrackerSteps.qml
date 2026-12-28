pragma ComponentBehavior: Bound
// The body of the tracker dialog: the step's component, by step name
// (App.trackers.step). The account steps read the connect flow; the Sync
// now steps read the sync flow; the link_ steps read the links flow.
import QtQuick
import MeManga.Backend
import MeManga.Theme

Loader {
    id: root

    required property Scheme pal
    required property TrackersViewModel tr
    readonly property TrackerConnectFlow flow: tr ? tr.connectFlow : null
    readonly property TrackerSyncFlow sync: tr ? tr.sync : null
    readonly property TrackerLinksFlow links: tr ? tr.links : null
    readonly property string step: tr ? tr.step : ""
    readonly property var body: item

    objectName: "trackerStep_" + root.step
    width: parent ? parent.width : 0
    active: root.flow !== null && root.sync !== null && root.links !== null
    sourceComponent: {
        switch (root.step) {
        case "setup":
            return setupStep
        case "intro":
        case "waiting":
            return connectStep
        case "paste":
            return pasteStep
        case "checking":
        case "saving":
        case "removing":
            return workingStep
        case "connected":
        case "disconnected":
            return resultStep
        case "sync_reading":
        case "sync_applying":
            return syncWorkingStep
        case "sync_review":
            return syncReviewStep
        case "sync_done":
            return syncDoneStep
        case "sync_empty":
        case "sync_outdated":
        case "sync_failed":
            return syncEndStep
        case "link_pick":
            return pickStep
        case "link_enter":
            return enterStep
        case "link_manage":
            return manageStep
        case "link_working":
            return linkWorkingStep
        case "link_replace":
        case "link_unlink":
        case "link_failed":
            return linkQuestionStep
        default:
            return questionStep
        }
    }

    Component {
        id: setupStep

        SetupStep {
            pal: root.pal
            flow: root.flow
        }
    }

    Component {
        id: connectStep

        ConnectStep {
            pal: root.pal
            flow: root.flow
        }
    }

    Component {
        id: pasteStep

        PasteStep {
            pal: root.pal
            flow: root.flow
            trackerName: root.tr ? root.tr.title : ""
        }
    }

    Component {
        id: workingStep

        WorkingStep {
            pal: root.pal
            paragraphs: root.flow ? root.flow.paragraphs : []
        }
    }

    Component {
        id: questionStep

        QuestionStep {
            pal: root.pal
            flow: root.flow
        }
    }

    Component {
        id: resultStep

        ResultStep {
            pal: root.pal
            paragraphs: root.flow ? root.flow.paragraphs : []
        }
    }

    Component {
        id: syncWorkingStep

        WorkingStep {
            pal: root.pal
            paragraphs: root.sync ? [root.sync.status, root.sync.duration]
                                    .filter(line => line !== "") : []
        }
    }

    Component {
        id: syncReviewStep

        SyncReviewStep {
            pal: root.pal
            sync: root.sync
        }
    }

    Component {
        id: syncDoneStep

        SyncDoneStep {
            pal: root.pal
            sync: root.sync
        }
    }

    Component {
        id: syncEndStep

        ResultStep {
            pal: root.pal
            paragraphs: root.sync ? [root.sync.status] : []
            listHeading: root.sync ? root.sync.notesHeading : ""
            lines: root.sync ? root.sync.noteLines : []
        }
    }

    Component {
        id: pickStep

        PickStep {
            pal: root.pal
            links: root.links
        }
    }

    Component {
        id: enterStep

        EnterStep {
            pal: root.pal
            links: root.links
        }
    }

    Component {
        id: manageStep

        ManageStep {
            pal: root.pal
            links: root.links
        }
    }

    Component {
        id: linkWorkingStep

        WorkingStep {
            pal: root.pal
            paragraphs: root.links ? [root.links.text] : []
        }
    }

    Component {
        id: linkQuestionStep

        ResultStep {
            pal: root.pal
            paragraphs: root.links ? [root.links.text] : []
        }
    }
}
