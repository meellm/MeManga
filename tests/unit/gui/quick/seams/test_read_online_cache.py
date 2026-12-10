"""The cache of chapters read online: measured, and cleared except the
chapters a reader holds."""

from __future__ import annotations

import pytest

from memanga.gui.quick.seams.read_online import FakeReadOnline, SourceReadOnline

from .test_read_online_source import Fetch

ENTRY = {"number": "3", "url": "https://source.test/3", "source": "source.test"}
MANGA = {"title": "Berserk", "source": "source.test"}


def _now(ms, fn):
    fn()


def _inline(fn, done, failed):
    try:
        result = fn()
    except Exception as error:  # noqa: BLE001
        failed(error)
    else:
        done(result)


@pytest.fixture
def seam(controller, tmp_path):
    return SourceReadOnline(controller, root=tmp_path / "online", defer=_now, run=_inline,
                            fetch=Fetch())


def _open(seam):
    folders = []
    seam.open(MANGA, ENTRY, lambda _token, folder: folders.append(folder),
              lambda _token, text: pytest.fail(text))
    (folder,) = folders
    return folder


def _size(folder):
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


# 33
def test_the_cache_is_counted_and_cleared_except_an_open_chapter(seam):
    assert seam.cache_bytes() == 0
    seam.clear_cache()  # no folder yet: nothing to do
    held = _open(seam)
    let_go = _open(seam)
    seam.release(let_go)
    let_go = _open(seam)
    stray = seam.root / "99"
    stray.mkdir()
    (stray / "page.png").write_bytes(b"x" * 300)

    assert seam.cache_bytes() == _size(held) + _size(let_go) + 300
    # A reader still holds `held` and `let_go`; only `stray` is nobody's.
    seam.clear_cache()
    assert sorted(p.name for p in seam.root.iterdir()) == sorted([held.name, let_go.name])
    seam.release(let_go)
    seam.clear_cache()
    assert [p.name for p in seam.root.iterdir()] == [held.name]
    assert seam.cache_bytes() == _size(held)


def test_a_folder_outside_the_root_is_never_cleared(seam, tmp_path):
    _open(seam)
    outside = tmp_path / "keep"
    outside.mkdir()
    (seam.root / "notes").mkdir()

    seam.clear_cache()

    assert outside.is_dir()
    # Only folders named by a token are the seam's own.
    assert (seam.root / "notes").is_dir()


def test_the_fake_counts_and_clears():
    fake = FakeReadOnline()
    fake.cache_size = 2048
    assert fake.cache_bytes() == 2048
    fake.clear_cache()
    assert (fake.cache_bytes(), fake.clears) == (0, 1)
