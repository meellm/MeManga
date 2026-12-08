// A small round status mark. The owning row or pill states the status in
// its accessible name.
import QtQuick
import MeManga.Theme

Rectangle {
    property Scheme pal: Theme.palette
    property string tone: "accent"
    property real size: 6

    implicitWidth: size
    implicitHeight: size
    width: size
    height: size
    radius: size / 2
    color: pal.tone(tone)
    antialiasing: true
    Accessible.ignored: true
}
