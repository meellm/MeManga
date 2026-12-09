"""Reading a chapter online: the setting, when a chapter can be read so,
and the sample seam's chapter of drawn pages in its own cache folder."""

from __future__ import annotations

import os

import pytest

from memanga.gui.quick.reader import sample_pages
from memanga.gui.quick.seams import read_online as ro
from memanga.gui.quick.seams.read_online import FakeReadOnline, SampleReadOnline

ENTRY = {"number": "12.5", "url": "https://source.test/12.5", "source": "source.test"}
MANGA = {"title": "Berserk", "sources": [{"url": "https://primary.test/b",
                                         "source": "primary.test"}]}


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
def root(tmp_path):
    return tmp_path / "cache" / "online"


@pytest.fixture
def seam(controller, root):
    return SampleReadOnline(controller, root=root, defer=_now, run=_inline)


def _open(seam, entry=ENTRY):
    answers = []
    token = seam.open(MANGA, entry, lambda t, folder: answers.append(("done", t, folder)),
                      lambda t, text: answers.append(("failed", t, text)))
    return token, answers


# ── the setting ─────────────────────────────────────────────────────


def test_the_setting_is_on_by_default_and_written(seam, controller, event_bus):
    published = []
    event_bus.subscribe(ro.EVENT, published.append)
    assert seam.enabled() is True
    assert seam.set_enabled(False) is None
    assert controller.config.get(ro.SETTING) is False
    assert seam.enabled() is False
    event_bus.poll()
    assert published == [{"on": False}]


def test_a_failed_save_leaves_the_setting(seam, controller, monkeypatch):
    def fail():
        raise OSError("disk full")

    monkeypatch.setattr(controller.config, "save", fail)
    error = seam.set_enabled(False)
    assert isinstance(error, OSError)
    assert seam.enabled() is True


def test_reading_online_needs_the_setting_the_network_and_an_address(seam, controller):
    assert seam.can_read(MANGA, ENTRY) is True
    assert seam.can_read(MANGA, {"number": "3"}) is False
    controller.network.is_online = False
    assert seam.can_read(MANGA, ENTRY) is False
    controller.network.is_online = True
    controller.config.set(ro.SETTING, False)
    assert seam.can_read(MANGA, ENTRY) is False


def test_the_source_is_the_entry_s_else_the_primary(seam):
    assert seam.source_of(MANGA, ENTRY) == "source.test"
    assert seam.source_of(MANGA, {"number": "1"}) == "primary.test"
    assert seam.source_of({"title": "x", "source": "single.test"}, {}) == "single.test"


# ── the sample chapter ──────────────────────────────────────────────


@pytest.mark.parametrize("chapter, pages", [("12.5", 17), ("9", 14), ("1", 15), ("x", 14),
                                            ("-3", 17)])
def test_the_page_count(chapter, pages):
    assert sample_pages.page_count(chapter) == pages


def test_the_sample_writes_readable_pages_into_its_own_folder(qapp, seam, root, tmp_path):
    from PySide6.QtGui import QImage

    waits = []
    seam._defer = lambda ms, fn: waits.append((ms, fn))
    token, answers = _open(seam)
    assert answers == [] and [ms for ms, _fn in waits] == [ro.OPEN_MS]
    waits[0][1]()
    assert answers == [("done", token, root / str(token))]
    folder = answers[0][2]
    pages = sorted(folder.iterdir())
    assert [p.name for p in pages] == [f"{n:03d}.jpg" for n in range(1, 18)]
    image = QImage(str(pages[0]))
    assert not image.isNull()
    assert (image.width(), image.height()) == (sample_pages.WIDTH, sample_pages.HEIGHT)
    cache = tmp_path / "cache"
    written = sorted(os.path.relpath(os.path.join(d, f), cache)
                     for d, _dirs, files in os.walk(cache) for f in files)
    assert written == [os.path.join("online", str(token), p.name) for p in pages]


def test_release_deletes_only_its_own_folders(qapp, seam, root, tmp_path):
    token, answers = _open(seam)
    folder = answers[0][2]
    other = tmp_path / "other" / "5"
    other.mkdir(parents=True)
    named = root / "notes"
    named.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")
    link = root / "77"
    link.symlink_to(outside, target_is_directory=True)
    for path in (other, named, link, root):
        seam.release(path)
    assert other.is_dir() and named.is_dir() and link.is_symlink()
    assert (outside / "keep.txt").exists()
    seam.release(folder)
    assert not folder.exists()


def test_the_first_open_empties_only_its_own_root(qapp, controller, root, tmp_path):
    left = root / "3"
    left.mkdir(parents=True)
    (left / "001.jpg").write_bytes(b"x")
    (root / "note.txt").write_text("kept")
    sibling = tmp_path / "cache" / "4"
    sibling.mkdir()
    seam = SampleReadOnline(controller, root=root, defer=_now, run=_inline)
    assert left.exists()  # nothing on disk is touched before an open
    _open(seam)
    assert not left.exists()
    assert (root / "note.txt").exists()
    assert sibling.exists()


def test_offline_fails_with_the_text(seam, controller, root):
    controller.network.is_online = False
    token, answers = _open(seam)
    assert answers == [("failed", token, ro.OFFLINE)]
    assert not root.exists()


def test_a_cancelled_open_never_answers(qapp, seam, root):
    waits = []
    seam._defer = lambda ms, fn: waits.append(fn)
    token, answers = _open(seam)
    seam.cancel(token)
    waits[0]()
    assert answers == []


def test_a_chapter_cancelled_while_written_is_deleted(qapp, seam, root):
    later = []
    seam._run = lambda fn, done, failed: later.append(lambda: done(fn()))
    token, answers = _open(seam)
    seam.cancel(token)
    later[0]()
    assert answers == []
    assert not (root / str(token)).exists()


def test_a_failed_write_says_so(seam, monkeypatch):
    def broken(folder, count):
        raise OSError("read-only")

    monkeypatch.setattr(sample_pages, "write_chapter", broken)
    token, answers = _open(seam)
    assert answers == [("failed", token, ro.NOT_OPENED)]


def test_the_fake_answers_at_once(tmp_path):
    fake = FakeReadOnline(tmp_path)
    answers = []
    token = fake.open(MANGA, ENTRY, lambda t, f: answers.append((t, f)), None)
    assert answers == [(token, tmp_path)]
    assert fake.opens == [("Berserk", "12.5")]
    assert fake.can_read(MANGA, ENTRY) and not fake.can_read(MANGA, {"number": "1"})
