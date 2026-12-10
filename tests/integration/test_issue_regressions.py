"""Regression tests for previously-fixed numbered bugs.

If any of these go red, a previously-fixed bug has come back.

| Issue | Description |
|---|---|
| #18 | Read chapters not tracked per chapter |
| #23 | Non-image format downloads written to root, not <dir>/<title>/ |
| #55 | Detail page blank when Email to Kindle delivery selected |

The interface's regressions (#13, #14, #15, #16, #20, #21, #32, #40,
#43, #45, #49, #104, #111) are covered by the Qt Quick tests that
tests/unit/gui/quick/COVERAGE.md names.
"""

from __future__ import annotations

import pytest


pytestmark = pytest.mark.integration


# ─────────────────────────────────────────────────────────────────────────
# #18 — Per-chapter read tracking
# ─────────────────────────────────────────────────────────────────────────


def test_issue_18_chapter_read_state_persists(state):
    state.mark_chapter_read("Naruto", "5")
    assert state.is_chapter_read("Naruto", "5")
    state.unmark_chapter_read("Naruto", "5")
    assert not state.is_chapter_read("Naruto", "5")


# ─────────────────────────────────────────────────────────────────────────
# #23 — Every output format under <dir>/<manga>/
# ─────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("fmt", ["pdf", "epub", "cbz", "zip", "jpg"])
def test_issue_23_all_formats_under_manga_subfolder(fmt, tmp_path,
                                                      patch_get_scraper):
    from memanga.downloader import download_chapter
    import types
    class S:
        def add_downloaded_chapter(self, *a, **k): pass
        def is_chapter_downloaded(self, *a, **k): return False
        def get_pending_backup(self, *a, **k): return None
        def set_pending_backup(self, *a, **k): pass
        def clear_pending_backup(self, *a, **k): pass
    out = tmp_path / "downloads"
    manga = {"title": "Bleach", "url": "https://mock.test/m",
             "source": "mock.test"}
    chapter = types.SimpleNamespace(
        number="1", title="", url="https://mock.test/c/1",
        source="mock.test", source_url="https://mock.test/c/1",
        is_backup=False)
    from pathlib import Path
    path = Path(download_chapter(manga, chapter, out, fmt, S()))
    assert path.relative_to(out).parts[0] == "Bleach"


# ─────────────────────────────────────────────────────────────────────────
# #55 — Detail page blank when Email to Kindle delivery is selected
# ─────────────────────────────────────────────────────────────────────────


def test_issue_55_email_enabled_is_bool(config):
    """email_enabled must be a real bool in every config state, never the
    kindle_email string leaking through `and` short-circuiting."""
    assert config.email_enabled is False  # default: local mode

    config.set("delivery.mode", "email")
    assert config.email_enabled is False  # email mode, no address yet

    config.set("email.kindle_email", "reader@kindle.com")
    assert config.email_enabled is True

    config.set("delivery.mode", "local")
    assert config.email_enabled is False
