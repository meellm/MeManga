"""Text folded for the contains-filters (S102): case, accents and the
Turkish dotted and dotless i do not matter."""

from __future__ import annotations

import pytest

from memanga.gui.quick.core import source_list
from memanga.gui.quick.core.import_filter import matches_text
from memanga.gui.quick.core.text_fold import fold


@pytest.mark.parametrize("needle, text", [
    ("istanbul", "İstanbul"),
    ("istanbul", "ISTANBUL"),
    ("İSTANBUL", "istanbul"),
    ("ısı", "ISI"),
    ("isi", "ısı"),
    ("cafe", "Café"),
    ("café", "CAFE"),
    ("strasse", "Straße"),
])
def test_fold_makes_them_equal(needle, text):
    assert fold(needle) == fold(text)


def test_fold_keeps_other_differences():
    assert fold("one piece") != fold("one peace")
    assert fold("") == "" and fold(None) == ""


def test_the_import_filter_folds():
    class View:
        title = "İstanbul"
        titles = ("Café Noir",)

    assert matches_text(View, "istanbul") and matches_text(View, "cafe")
    assert not matches_text(View, "berserk")


def test_the_sources_filter_folds():
    entry = {"domains": ["mangadex.org"], "language": "en"}
    assert source_list.matches(entry, "MANGADEX", "all")
    assert not source_list.matches(entry, "pill", "all")
