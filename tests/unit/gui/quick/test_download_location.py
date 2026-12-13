"""The first-run download folder question's checks (S43: FR05), as the
widget's ``download_location_dialog``: asked once for a new library; a
folder is usable when ``memanga doctor`` says so, and checking it never
changes the setting or creates the folder."""

from __future__ import annotations

import os
import sys

import pytest

from memanga.gui.quick.core import download_location as location


def test_asked_for_a_new_library_once(config):
    assert location.needs_download_location(config)
    config.set(location.CONFIRMED_KEY, True)
    assert not location.needs_download_location(config)


def test_a_library_with_manga_is_left_alone(config, sample_manga):
    config.set("manga", [sample_manga])
    assert not location.needs_download_location(config)


def test_without_a_config_nothing_is_asked():
    assert not location.needs_download_location(None)


def test_the_folder_check(config, tmp_path):
    before = config.get("delivery.download_dir")
    assert location.download_dir_problem(config, "   ") == location.NO_FOLDER
    assert location.download_dir_problem(config, str(tmp_path / "new" / "folder")) is None
    assert location.download_dir_problem(config, str(tmp_path)) is None
    a_file = tmp_path / "file.txt"
    a_file.write_text("x", encoding="utf-8")
    assert "not a directory" in location.download_dir_problem(config, str(a_file))
    # Checking never changes the setting or creates the folder.
    assert config.get("delivery.download_dir") == before
    assert not (tmp_path / "new").exists()


@pytest.mark.skipif(sys.platform == "win32" or getattr(os, "geteuid", lambda: 1)() == 0,
                    reason="folder permissions are not enforced here")
def test_an_unwritable_folder_is_refused(config, tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        assert "not writable" in location.download_dir_problem(config, str(locked))
        problem = location.download_dir_problem(config, str(locked / "inside"))
        assert "cannot be created" in problem
    finally:
        locked.chmod(0o700)


def test_a_check_that_raises_says_why_and_restores_the_setting(config, monkeypatch):
    from memanga import doctor

    def broken(_config, state=None):
        raise OSError("disk gone")

    before = config.get("delivery.download_dir")
    monkeypatch.setattr(doctor, "check_download_dir", broken)
    assert location.download_dir_problem(config, "/somewhere") == "disk gone"

    def silent(_config, state=None):
        raise OSError()

    monkeypatch.setattr(doctor, "check_download_dir", silent)
    assert location.download_dir_problem(config, "/somewhere") == "OSError"
    assert config.get("delivery.download_dir") == before
