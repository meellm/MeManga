"""Every string the interface shows is marked for translation: a text,
placeholder, title, accessible name or description, tooltip or button
label set in QML holds no plain string with a word in it outside
``qsTr(...)``. (Python strings stay plain; the app is English only.)"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
QML = ROOT / "memanga" / "gui" / "qml"

PROPERTIES = ("text", "placeholderText", "title", "Accessible.name", "Accessible.description",
              "ToolTip.text", "label")
ASSIGNMENT = re.compile(r"^\s*(?:" + "|".join(re.escape(p) for p in PROPERTIES)
                        + r")\s*:\s*(.+)$")
_STRING = r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\''
LITERAL = re.compile(_STRING)
TRANSLATED = re.compile(r"qsTr\(\s*(?:" + _STRING + r")")
# A string compared with a value (`step === "confirm"`) is never shown.
COMPARED = re.compile(r"[!=]==?\s*(?:" + _STRING + r")|(?:" + _STRING + r")\s*[!=]==?")
WORD = re.compile(r"[^\W\d_]")
# Plain strings with letters that are not words to translate.
NOT_WORDS = {
    '"MeManga"': "the app's name",
    '"https://…"': "the start of a link",
    '"https://mangadex.org/title/…"': "the shape of a link",
}


def _untranslated(line):
    """The plain string literals with a letter in the value of ``line``'s
    shown-text property; [] for any other line."""
    match = ASSIGNMENT.match(line)
    if not match:
        return []
    value = COMPARED.sub("", TRANSLATED.sub("qsTr(", match.group(1)))
    return [s for s in LITERAL.findall(value) if WORD.search(s) and s not in NOT_WORDS]


def _qml_files():
    return sorted(QML.rglob("*.qml"))


@pytest.mark.parametrize("path", _qml_files(), ids=lambda p: p.relative_to(QML).as_posix())
def test_shown_strings_are_marked_for_translation(path):
    found = [f"{n}: {line.strip()}"
             for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if _untranslated(line)]
    assert found == []


def test_the_scan_tells_marked_from_plain():
    assert _untranslated('    text: qsTr("Add manga")') == []
    assert _untranslated('    text: qsTr("%1 of %2").arg(a).arg(b)') == []
    assert _untranslated('    text: " · " + root.vm.summaryText') == []
    assert _untranslated('    text: "✕"') == []
    assert _untranslated('    title: "MeManga"') == []
    assert _untranslated('    text: "Add manga"') == ['"Add manga"']
    assert _untranslated("    ToolTip.text: busy ? 'Wait' : qsTr(\"Go\")") == ["'Wait'"]
    assert _untranslated('    objectName: "addManga"') == []
    assert _untranslated('    text: step === "confirm" ? qsTr("Back") : "Next"') == ['"Next"']


def test_every_allowed_string_is_still_in_use():
    text = "\n".join(p.read_text(encoding="utf-8") for p in _qml_files())
    assert [s for s in NOT_WORDS if s not in text] == []
