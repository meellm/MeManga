"""The Qt Quick interface shows every feature of the design as working:
no "not available yet" or "coming soon" in its code or its QML. A feature
without its real backend talks to a sample seam instead (see
``runtime.stub_seams``)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
TREES = (ROOT / "memanga" / "gui" / "quick", ROOT / "memanga" / "gui" / "qml")
PHRASES = re.compile(r"not available yet|coming soon", re.IGNORECASE)


def _sources():
    for tree in TREES:
        for path in sorted(tree.rglob("*")):
            if path.suffix in (".py", ".qml", ".js") and "__pycache__" not in path.parts:
                yield path


def test_the_trees_are_there():
    assert len(list(_sources())) > 100


def test_no_feature_says_it_is_not_there_yet():
    found = [f"{path.relative_to(ROOT)}:{number}"
             for path in _sources()
             for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if PHRASES.search(line)]
    assert found == []


def test_the_scraper_card_never_claims_an_update_it_did_not_make():
    # The scrapers arrive with a newer release; the card only checks for
    # one and opens its page.
    text = (ROOT / "memanga" / "gui" / "quick" / "viewmodels" / "scraper_updates.py"
            ).read_text(encoding="utf-8")
    assert "scrapers were updated" not in text
    assert "Updating " not in text
