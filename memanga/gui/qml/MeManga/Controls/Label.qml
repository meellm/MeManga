// Plain text in a theme tone. Text is never read as markup: titles and
// source names come from websites.
import QtQuick
import MeManga.Theme

Text {
    property Scheme pal: Theme.palette
    property string tone: "ink"

    color: pal.tone(tone)
    font: Theme.body
    textFormat: Text.PlainText
    elide: Text.ElideRight
    wrapMode: Text.NoWrap
    renderType: Theme.textRenderType(Screen.devicePixelRatio)
    Accessible.role: Accessible.StaticText
    Accessible.name: text
}
