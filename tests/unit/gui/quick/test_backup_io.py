"""The library backup as files: export, the problems a file can have, and
the writes that replace the library or add to it. Ports the value parts
of the widget's import and export tests (``pages/test_pages.py``)."""

from __future__ import annotations

import errno
import json
import os

import pytest

from memanga.gui.quick.core import backup_io
from memanga.gui.quick.core.backup_io import (NOT_A_BACKUP, NOT_JSON, BackupProblem, export_to,
                                              read_backup, write_merge, write_replace)

LIBRARY = [{"title": "Berserk", "source": "mangadex.org", "url": "https://mangadex.org/b",
            "status": "reading"},
           {"title": "Claymore", "source": "mangadex.org", "url": "https://mangadex.org/c",
            "status": "plan"}]


def _write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# 15
def test_export_writes_the_payload_and_returns_the_count(config, state, tmp_path):
    config.set("manga", [dict(m) for m in LIBRARY])
    state.set("manga", {"Berserk": {"downloaded": ["1"],
                                    "tracker_sync": {"anilist": {"remote": 3}}}})
    target = tmp_path / "out" / "memanga_export.json"
    target.parent.mkdir()

    assert export_to(target, config, state) == 2

    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert [m["title"] for m in data["manga"]] == ["Berserk", "Claymore"]
    assert data["state"]["Berserk"]["downloaded"] == ["1"]
    # Remote snapshots are never exported.
    assert "tracker_sync" not in data["state"]["Berserk"]
    assert sorted(p.name for p in target.parent.iterdir()) == ["memanga_export.json"]


# 16
def test_export_leaves_no_partial_file_when_the_write_fails(config, state, tmp_path,
                                                            monkeypatch):
    config.set("manga", [dict(m) for m in LIBRARY])
    # A folder of its own: the config fixture keeps its home in tmp_path.
    target = tmp_path / "out" / "memanga_export.json"
    target.parent.mkdir()
    target.write_text("the old export", encoding="utf-8")

    def broken(data, file, **kwargs):
        file.write('{"version": 1, "ma')
        raise OSError("disk full")

    monkeypatch.setattr(backup_io.json, "dump", broken)
    with pytest.raises(OSError):
        export_to(target, config, state)

    assert target.read_text(encoding="utf-8") == "the old export"
    # No temporary file is left beside it.
    assert [p.name for p in target.parent.iterdir()] == ["memanga_export.json"]


# 16b
def test_export_into_a_folder_that_refuses_files_fails_at_once(config, state, tmp_path,
                                                               monkeypatch):
    """A refused temporary file is not retried (old Pythons on Windows
    tried again almost without end) and nothing is left behind."""
    config.set("manga", [dict(m) for m in LIBRARY])
    target = tmp_path / "out" / "memanga_export.json"
    target.parent.mkdir()
    real_open = os.open
    creates = []

    def refuse(path, flags, *args, **kwargs):
        if flags & os.O_EXCL:
            creates.append(path)
            raise PermissionError(errno.EACCES, "Permission denied", path)
        return real_open(path, flags, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(os, "open", refuse)
        with pytest.raises(PermissionError):
            export_to(target, config, state)
    assert len(creates) == 1
    assert list(target.parent.iterdir()) == []


# 17
@pytest.mark.parametrize("content, text", [
    ("{not json", NOT_JSON),
    (json.dumps({"manga": []}), "Not a MeManga backup: no version field"),
    (json.dumps({"version": 9, "manga": []}),
     "Backup version 9 is newer than this app supports (max 1); update MeManga"),
    (json.dumps({"version": 1, "manga": {"title": "A"}}), NOT_A_BACKUP),
    (json.dumps({"version": 1, "manga": [
        {"title": "Linked", "status": "plan",
         "trackers": {"anilist": {"id": 101, "account_id": 5}}}]}),
     "Invalid backup: manga entry 1 ('Linked'): trackers must be"),
])
def test_read_backup_problems(tmp_path, content, text):
    path = tmp_path / "backup.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(BackupProblem) as raised:
        read_backup(path)

    assert raised.value.text.startswith(text)


def test_read_backup_drops_remote_snapshots(tmp_path):
    path = _write(tmp_path / "backup.json", {"version": 1, "manga": LIBRARY, "state": {
        "Berserk": {"read_chapters": ["1"], "tracker_sync": {"anilist": {}}}}})

    manga, manga_state = read_backup(path)

    assert [m["title"] for m in manga] == ["Berserk", "Claymore"]
    assert manga_state == {"Berserk": {"read_chapters": ["1"]}}


# 18
def test_replace_sets_config_then_state(config, state):
    config.set("manga", [{"title": "Old", "status": "reading"}])
    state.set("manga", {"Old": {"downloaded": ["1"]}})
    order = []
    save = config.save

    def saved():
        order.append(("config saved", state.get("manga")))
        save()

    config.save = saved

    assert write_replace(config, state, LIBRARY, {"Berserk": {"downloaded": ["7"]}}) == 2

    assert [m["title"] for m in config.get("manga")] == ["Berserk", "Claymore"]
    assert state.get("manga") == {"Berserk": {"downloaded": ["7"]}}
    # The config was saved while the state was still the old one.
    assert order == [("config saved", {"Old": {"downloaded": ["1"]}})]


def test_a_failed_config_save_restores_the_list(config, state):
    old = [{"title": "Old", "status": "reading"}]
    config.set("manga", old)
    state.set("manga", {"Old": {"downloaded": ["1"]}})

    def refuse():
        raise OSError("disk full")

    config.save = refuse
    with pytest.raises(OSError):
        write_replace(config, state, LIBRARY, {})
    with pytest.raises(OSError):
        write_merge(config, state, LIBRARY, {})

    assert config.get("manga") == old
    assert state.get("manga") == {"Old": {"downloaded": ["1"]}}


# 19
def test_merge_adds_only_new_titles_without_regard_to_case_and_merges_state_with_aliases(
        config, state):
    config.set("manga", [{"title": "Berserk", "url": "local", "status": "reading"}])
    state.set("manga", {"Berserk": {"downloaded": ["1"], "read_chapters": ["1"]}})
    imported = [{"title": "BERSERK", "url": "imported", "status": "plan"},
                {"title": "Claymore", "url": "c", "status": "plan"},
                {"title": "claymore", "url": "twice", "status": "plan"}]
    imported_state = {"BERSERK": {"downloaded": ["2"], "read_chapters": ["2"]},
                      "Claymore": {"downloaded": ["5"]}}

    assert write_merge(config, state, imported, imported_state) == 1

    titles = [(m["title"], m["url"]) for m in config.get("manga")]
    assert titles == [("Berserk", "local"), ("Claymore", "c")]
    merged = state.get("manga")
    assert sorted(merged["Berserk"]["downloaded"]) == ["1", "2"]
    assert "BERSERK" not in merged
    assert merged["Claymore"]["downloaded"] == ["5"]


def test_merge_with_nothing_new_adds_nothing(config, state):
    config.set("manga", [dict(m) for m in LIBRARY])

    assert write_merge(config, state, [{"title": "berserk"}], {}) == 0
    assert len(config.get("manga")) == 2
