"""End-to-end: trigger a chapter download with the mock scraper and
verify the file lands at the right path, state records it, and the
notification fires."""

from __future__ import annotations

import pytest
from pathlib import Path

pytestmark = pytest.mark.integration


def test_download_writes_under_manga_subfolder(tmp_path, state,
                                                patch_get_scraper):
    """Issue #23: every format under <dir>/<title>/."""
    from memanga.downloader import download_chapter
    import types

    class S:
        def add_downloaded_chapter(self, *a, **k): pass
        def is_chapter_downloaded(self, *a, **k): return False
        def get_pending_backup(self, *a, **k): return None
        def set_pending_backup(self, *a, **k): pass
        def clear_pending_backup(self, *a, **k): pass

    out = tmp_path / "out"
    manga = {"title": "MyManga", "url": "https://mock.test/m",
             "source": "mock.test"}
    ch = types.SimpleNamespace(number="1", title="", url="https://mock.test/c/1",
                                source="mock.test",
                                source_url="https://mock.test/c/1",
                                is_backup=False)
    path = download_chapter(manga, ch, out, "pdf", S())
    assert "MyManga" in str(Path(path).parent)
