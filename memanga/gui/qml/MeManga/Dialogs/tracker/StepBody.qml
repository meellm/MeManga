// The body of one step of the tracker dialog: a column, 14 px between its
// parts. `firstControl` takes the focus when the step is shown (null: the
// dialog's footer decides).
import QtQuick
import MeManga.Theme

Column {
    required property Scheme pal
    property Item firstControl: null

    width: parent ? parent.width : 0
    spacing: 14
}
